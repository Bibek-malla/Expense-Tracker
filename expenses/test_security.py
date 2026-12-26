"""API, access control, rate limiting and query-count tests."""
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APITestCase

from .models import Budget, Expense

PASSWORD = "Str0ng-pass-phrase!"


class Base(APITestCase):
    def setUp(self):
        cache.clear()  # rate-limit counters must not leak between tests
        self.alice = User.objects.create_user("alice", "alice@example.com", PASSWORD)
        self.bob = User.objects.create_user("bob", "bob@example.com", PASSWORD)
        self.bobs = Expense.objects.create(user=self.bob, amount="10", description="Bob lunch")

    def tokens(self, username="alice", password=PASSWORD):
        return self.client.post("/api/v1/auth/token/", {"username": username, "password": password})

    def authorize(self, access):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")


class JWTTests(Base):
    def test_register_then_login_with_username_or_email(self):
        response = self.client.post("/api/v1/auth/register/",
                                    {"username": "cara", "email": "Cara@Example.com", "password": PASSWORD})
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("password", response.data)
        self.assertEqual(self.tokens("cara").status_code, 200)
        self.assertEqual(self.tokens("cara@example.com").status_code, 200)

    def test_register_rejects_weak_password_and_duplicate_email(self):
        weak = self.client.post("/api/v1/auth/register/",
                                {"username": "d", "email": "d@example.com", "password": "12345678"})
        dupe = self.client.post("/api/v1/auth/register/",
                                {"username": "e", "email": "ALICE@example.com", "password": PASSWORD})
        self.assertEqual((weak.status_code, dupe.status_code), (400, 400))

    def test_protected_endpoints_need_a_token(self):
        for url in ("/api/v1/expenses/", "/api/v1/budgets/", "/api/v1/summary/", "/api/v1/auth/me/"):
            self.assertEqual(self.client.get(url).status_code, 401, url)

    def test_session_cookie_does_not_open_the_api(self):
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get("/api/v1/expenses/").status_code, 401)

    def test_refresh_rotates_and_logout_blacklists(self):
        first = self.tokens().data
        second = self.client.post("/api/v1/auth/token/refresh/", {"refresh": first["refresh"]})
        self.assertEqual(second.status_code, 200)
        reused = self.client.post("/api/v1/auth/token/refresh/", {"refresh": first["refresh"]})
        self.assertEqual(reused.status_code, 401)
        self.authorize(second.data["access"])
        self.assertEqual(self.client.post("/api/v1/auth/logout/", {"refresh": second.data["refresh"]}).status_code, 204)
        after = self.client.post("/api/v1/auth/token/refresh/", {"refresh": second.data["refresh"]})
        self.assertEqual(after.status_code, 401)

    def test_cannot_log_out_someone_else(self):
        bobs = self.tokens("bob").data
        self.authorize(self.tokens().data["access"])
        response = self.client.post("/api/v1/auth/logout/", {"refresh": bobs["refresh"]})
        self.assertEqual(response.status_code, 400)

    def test_password_change_revokes_old_tokens(self):
        old = self.tokens().data
        self.authorize(old["access"])
        changed = self.client.post("/api/v1/auth/password/",
                                   {"old_password": PASSWORD, "password": "Another-long-phrase-9"})
        self.assertEqual(changed.status_code, 204)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.client.credentials()
        stale = self.client.post("/api/v1/auth/token/refresh/", {"refresh": old["refresh"]})
        self.assertEqual(stale.status_code, 401)


class APITests(Base):
    def setUp(self):
        super().setUp()
        self.authorize(self.tokens().data["access"])

    def test_crud_and_owner_is_taken_from_token(self):
        created = self.client.post("/api/v1/expenses/", {
            "amount": "99.50", "description": "Momo", "category": "food", "user": self.bob.pk})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(Expense.objects.get(pk=created.data["id"]).user, self.alice)
        url = f"/api/v1/expenses/{created.data['id']}/"
        self.assertEqual(self.client.patch(url, {"amount": "100"}).data["amount"], "100.00")
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_other_users_rows_are_invisible(self):
        url = f"/api/v1/expenses/{self.bobs.pk}/"
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.patch(url, {"amount": "1"}).status_code, 404)
        self.assertEqual(self.client.delete(url).status_code, 404)
        self.assertEqual(self.client.get("/api/v1/expenses/").data["count"], 0)

    def test_validation_and_filters(self):
        self.assertEqual(self.client.post("/api/v1/expenses/", {"amount": "-5", "description": "x"}).status_code, 400)
        self.assertEqual(self.client.get("/api/v1/expenses/?date_from=nonsense").status_code, 400)
        Expense.objects.create(user=self.alice, amount="5", description="Bus", category="transport")
        Expense.objects.create(user=self.alice, amount="9", description="Tea", category="food")
        data = self.client.get("/api/v1/expenses/?category=food").data
        self.assertEqual([e["description"] for e in data["results"]], ["Tea"])

    def test_page_size_is_capped(self):
        Expense.objects.bulk_create(Expense(user=self.alice, amount=1, description="x") for _ in range(120))
        self.assertEqual(len(self.client.get("/api/v1/expenses/?page_size=10000").data["results"]), 100)

    def test_budget_and_summary(self):
        Expense.objects.create(user=self.alice, amount="90", description="Food", category="food")
        self.assertEqual(self.client.post("/api/v1/budgets/", {"category": "food", "amount": "100"}).status_code, 201)
        self.assertEqual(self.client.post("/api/v1/budgets/", {"category": "food", "amount": "5"}).status_code, 400)
        data = self.client.get("/api/v1/summary/").data
        self.assertEqual(data["month_total"], "90.00")
        self.assertEqual(data["budgets"][0]["state"], "near")

    def test_export_has_only_my_rows_and_defuses_formulas(self):
        Expense.objects.create(user=self.alice, amount="1", description="=HYPERLINK(1)")
        body = self.client.get("/api/v1/expenses/export/").content.decode()
        self.assertIn("'=HYPERLINK(1)", body)
        self.assertNotIn("Bob lunch", body)


class RateLimitTests(Base):
    def test_api_login_is_throttled(self):
        codes = [self.tokens(password="wrong").status_code for _ in range(6)]
        self.assertEqual(codes, [401] * 5 + [429])

    def test_web_login_is_throttled(self):
        data = {"username": "alice", "password": "wrong"}
        codes = [self.client.post(reverse("login"), data).status_code for _ in range(9)]
        self.assertEqual(codes, [200] * 8 + [429])

    def test_spoofed_forwarded_header_does_not_reset_the_limit(self):
        codes = [self.client.post(reverse("login"), {"username": "alice", "password": "no"},
                                  HTTP_X_FORWARDED_FOR=f"10.0.0.{i}").status_code for i in range(9)]
        self.assertEqual(codes[-1], 429)


@override_settings(ADMIN_OWNER_USERNAME="owner")
class AdminTests(Base):
    def test_hidden_from_visitors_users_and_other_superusers(self):
        other = User.objects.create_superuser("other", "o@example.com", PASSWORD)
        for user in (None, self.alice, other):
            self.client.logout()
            if user:
                self.client.force_login(user)
            for url in ("/admin/", "/admin", "/admin/login/", "/admin/expenses/expense/"):
                self.assertEqual(self.client.get(url).status_code, 404, (user, url))

    def test_owner_gets_in(self):
        owner = User.objects.create_superuser("owner", "me@example.com", PASSWORD)
        self.client.force_login(owner)
        for url in ("/admin/", "/admin/expenses/expense/", "/admin/expenses/budget/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get("/"), 'href="/admin/"')

    @override_settings(ADMIN_OWNER_USERNAME="")
    def test_closed_when_no_owner_configured(self):
        self.client.force_login(User.objects.create_superuser("owner", "me@example.com", PASSWORD))
        self.assertEqual(self.client.get("/admin/").status_code, 404)


class WebTests(Base):
    def test_register_redirects_to_login(self):
        response = self.client.post(reverse("register"), {
            "username": "newbie", "email": "n@example.com", "password1": PASSWORD, "password2": PASSWORD})
        self.assertRedirects(response, reverse("login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_every_page_renders_with_data(self):
        self.client.force_login(self.alice)
        expense = Expense.objects.create(user=self.alice, amount="20", description="Tea", category="food")
        Budget.objects.create(user=self.alice, category="all", amount="100")
        for name in ("dashboard", "expense_list", "expense_add", "budgets", "summary", "account", "api-docs"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        for name in ("expense_edit", "expense_delete"):
            self.assertEqual(self.client.get(reverse(name, args=[expense.pk])).status_code, 200, name)
        for query in ("?month=2026-01", "?month=0001-01", "?month=bad"):
            self.assertEqual(self.client.get(reverse("summary") + query).status_code, 200)
        self.assertEqual(self.client.get("/expenses/?date_from=2026-13-45&page=999").status_code, 200)
        self.assertEqual(self.client.get("/healthz/").json(), {"status": "ok"})

    def test_budget_save_replace_and_privacy(self):
        self.client.force_login(self.alice)
        for amount in ("100", "200"):
            self.client.post(reverse("budgets"), {"category": "all", "amount": amount})
        self.assertEqual(Budget.objects.get(user=self.alice).amount, Decimal("200"))
        other = Budget.objects.create(user=self.bob, category="all", amount="5")
        self.assertEqual(self.client.post(reverse("budget_delete", args=[other.pk])).status_code, 404)

    def test_dashboard_queries_do_not_grow_with_data(self):
        self.client.force_login(self.alice)

        def count():
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(reverse("dashboard"))
            return len(ctx)

        few = count()
        Expense.objects.bulk_create(Expense(user=self.alice, amount=1, description="x") for _ in range(200))
        self.assertEqual(count(), few)
        self.assertLessEqual(few, 22)  # fixed cost of the dashboard sections and the quick add form

    def test_database_rejects_bad_rows(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Expense.objects.create(user=self.alice, amount="-1", description="bad")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user("clone", "ALICE@EXAMPLE.COM", PASSWORD)

# 💸 Expense Tracker

A beginner-friendly personal expense tracker built with **Django**, **SQLite**, and **vanilla HTML/CSS/JavaScript**.
Record your spending, search and filter it, and see where your money goes.

## Features
- 🔐 Register, log in, log out (Django's built-in authentication + CSRF protection)
- 🔒 Private data: users can only see, edit, and delete their **own** expenses
- 📊 Dashboard: total, this month, transaction count, recent expenses, category breakdown, monthly chart
- ➕ Add / ✏️ edit / 🗑️ delete expenses (amount, category, description, date, payment method)
- 🔎 Search by description, filter by category and date range, sort by date or amount
- 📈 Summary page with spending by category and by month
- 📱 Responsive sidebar layout, works on desktop and mobile
- ✅ Automated tests, including privacy checks

## Tech stack
Python · Django · SQLite · HTML templates · CSS · Vanilla JavaScript (canvas chart, no libraries)

## Getting started

```bash
# 1. Clone
git clone https://github.com/Bibek-malla/expense-tracker.git
cd expense-tracker

# 2. Create and activate a virtual environment
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # macOS / Linux

# 3. Install dependencies
pip install -r requirements.txt

# 4. Create the database tables
python manage.py migrate

# 5. (Optional) create an admin user for /admin/
python manage.py createsuperuser

# 6. Run the server
python manage.py runserver
```

Open <http://127.0.0.1:8000/>, register an account, and start adding expenses.

## Running tests
```bash
python manage.py test
```

## Project structure
```
expense-tracker/
├── manage.py
├── requirements.txt
├── config/                  # project settings and root URLs
│   ├── settings.py
│   ├── urls.py
│   ├── wsgi.py
│   └── asgi.py
├── expenses/                # the app
│   ├── models.py            # Expense model (linked to Django's User)
│   ├── forms.py             # ExpenseForm (ModelForm)
│   ├── views.py             # dashboard, list, add/edit/delete, summary, register
│   ├── urls.py
│   ├── admin.py
│   ├── tests.py
│   └── migrations/
├── templates/               # base layout, pages, partials, auth pages
└── static/
    ├── css/style.css
    └── js/script.js         # sidebar, filters, canvas charts
```

## Security notes
- Every query is filtered by `request.user`; edit/delete use `get_object_or_404(..., user=request.user)`, so changing an ID in the URL returns 404.
- All forms include CSRF tokens; delete and logout only work through POST.

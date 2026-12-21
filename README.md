# Cashflow

Know where your money goes.

A simple personal expense tracker built with **Django, PostgreSQL, HTML, CSS, and JavaScript**. It helps users manage their daily expenses and keep track of their spending.

## Features

- User registration and authentication
- Add, edit, and delete expenses and income
- Monthly overall and category budgets with warnings at 80%
- Savings goals with contributions
- Dashboard with spending overview
- Search, filter, and sort expenses
- Monthly and category-wise spending summaries
- Responsive design for desktop and mobile
- User-specific expense privacy
- Automated tests

## Tech Stack

Python · Django · PostgreSQL · HTML · CSS · JavaScript

## Getting Started

**1. Clone the repository**

```bash
git clone https://github.com/Bibek-malla/expense-tracker.git
cd expense-tracker
```

**2. Create and activate a virtual environment**

```bash
python -m venv venv
venv\Scripts\activate
```

**3. Install dependencies**

```bash
pip install -r requirements.txt
```

**4. Set up PostgreSQL**

Create a database named `expense_tracker` and create a `.env` file in the project root:

```env
POSTGRES_DB=expense_tracker
POSTGRES_USER=postgres
POSTGRES_PASSWORD=yourpassword
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
```

**5. Run migrations and start the server**

```bash
python manage.py migrate
python manage.py runserver
```

Open http://127.0.0.1:8000/ and register an account.

## Running Tests

```bash
python manage.py test
```
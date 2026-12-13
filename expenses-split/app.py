from functools import wraps
import os
import secrets
import sqlite3
from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)

DB_PATH = os.environ.get("DB_PATH", "/data/expenses.db")


def get_or_create_secret_key() -> str:
  env_key = os.environ.get("SECRET_KEY")
  if env_key:
    return env_key
  data_dir = os.path.dirname(DB_PATH) or "."
  key_file = os.path.join(data_dir, ".secret_key")
  try:
    os.makedirs(data_dir, exist_ok=True)
    if os.path.exists(key_file):
      with open(key_file, "r", encoding="utf-8") as f:
        return f.read().strip()
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
      f.write(key)
    return key
  except OSError:
    return "dev-fallback-secret-key"


app.secret_key = get_or_create_secret_key()


def get_db():
  if "db" not in g:
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    g.db = sqlite3.connect(DB_PATH)
    g.db.row_factory = sqlite3.Row
    g.db.execute("PRAGMA foreign_keys = ON")
  return g.db


@app.teardown_appcontext
def close_db(exception=None):
  db = g.pop("db", None)
  if db is not None:
    db.close()


def init_db():
  os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
  with sqlite3.connect(DB_PATH) as conn:
    conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """)
    conn.execute("""
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                description TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            )
            """)
    conn.commit()


init_db()


def login_required(view):
  @wraps(view)
  def wrapped_view(**kwargs):
    if g.user is None:
      return redirect(url_for("login"))
    return view(**kwargs)

  return wrapped_view


@app.before_request
def load_logged_in_user():
  user_id = session.get("user_id")
  if user_id is None:
    g.user = None
  else:
    g.user = (
        get_db()
        .execute(
            "SELECT id, username, is_active FROM users WHERE id = ?", (user_id,)
        )
        .fetchone()
    )


def compute_settlements(balances):
  """Given a list of dicts [{'username': str, 'net_cents': float}, ...],

  compute minimum transactions [{'from': debtor, 'to': creditor, 'amount':
  float}] to settle all balances among active users.
  """
  debtors = []
  creditors = []
  for b in balances:
    net = round(b["net_cents"])
    if net < -1:
      debtors.append({"username": b["username"], "amount": -net})
    elif net > 1:
      creditors.append({"username": b["username"], "amount": net})

  debtors.sort(key=lambda x: x["amount"], reverse=True)
  creditors.sort(key=lambda x: x["amount"], reverse=True)

  settlements = []
  i, j = 0, 0
  while i < len(debtors) and j < len(creditors):
    debtor = debtors[i]
    creditor = creditors[j]
    transfer_cents = min(debtor["amount"], creditor["amount"])
    if transfer_cents > 0:
      settlements.append({
          "from": debtor["username"],
          "to": creditor["username"],
          "amount": transfer_cents / 100.0,
      })
    debtor["amount"] -= transfer_cents
    creditor["amount"] -= transfer_cents
    if debtor["amount"] == 0:
      i += 1
    if creditor["amount"] == 0:
      j += 1

  return settlements


@app.route("/")
@login_required
def index():
  db = get_db()
  users = db.execute(
      """
        SELECT u.id, u.username, u.is_active,
               COALESCE(SUM(e.amount_cents), 0) AS paid_cents
        FROM users u
        LEFT JOIN expenses e ON e.user_id = u.id
        GROUP BY u.id
        ORDER BY u.username ASC
        """
  ).fetchall()

  active_users = [u for u in users if u["is_active"]]
  total_active_cents = sum(u["paid_cents"] for u in active_users)
  active_count = len(active_users)
  equal_share_cents = (
      (total_active_cents / active_count) if active_count > 0 else 0.0
  )

  max_paid_cents = max((u["paid_cents"] for u in active_users), default=0)

  user_tallies = []
  for u in active_users:
    net_cents = u["paid_cents"] - equal_share_cents
    diff_from_top_cents = max_paid_cents - u["paid_cents"]
    user_tallies.append({
        "id": u["id"],
        "username": u["username"],
        "paid": u["paid_cents"] / 100.0,
        "paid_cents": u["paid_cents"],
        "net": net_cents / 100.0,
        "net_cents": net_cents,
        "diff_from_top": diff_from_top_cents / 100.0,
    })

  settlements = compute_settlements(user_tallies)

  expenses = db.execute(
      """
        SELECT e.id, e.description, e.amount_cents, e.created_at,
               u.username, u.is_active
        FROM expenses e
        JOIN users u ON e.user_id = u.id
        ORDER BY e.created_at DESC, e.id DESC
        """
  ).fetchall()

  return render_template(
      "index.html",
      users=users,
      active_users=active_users,
      user_tallies=user_tallies,
      total_spent=total_active_cents / 100.0,
      equal_share=equal_share_cents / 100.0,
      settlements=settlements,
      expenses=expenses,
  )


@app.route("/register", methods=("GET", "POST"))
def register():
  if request.method == "POST":
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    db = get_db()
    error = None

    if not username:
      error = "Username is required."
    elif not password:
      error = "Password is required."

    if error is None:
      try:
        cursor = db.execute(
            "INSERT INTO users (username, password_hash, is_active) VALUES (?,"
            " ?, 1)",
            (username, generate_password_hash(password)),
        )
        db.commit()
        if g.user is None:
          session.clear()
          session["user_id"] = cursor.lastrowid
          flash(f"Welcome, {username}! Account created.", "success")
          return redirect(url_for("index"))
        else:
          flash(f"User '{username}' created.", "success")
          return redirect(url_for("index"))
      except sqlite3.IntegrityError:
        error = f"User '{username}' is already registered."

    flash(error, "error")

  return render_template("register.html")


@app.route("/login", methods=("GET", "POST"))
def login():
  if request.method == "POST":
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    db = get_db()
    error = None
    user = db.execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()

    if user is None or not check_password_hash(
        user["password_hash"], password
    ):
      error = "Incorrect username or password."

    if error is None:
      session.clear()
      session["user_id"] = user["id"]
      return redirect(url_for("index"))

    flash(error, "error")

  return render_template("login.html")


@app.route("/logout", methods=("POST",))
def logout():
  session.clear()
  return redirect(url_for("login"))


@app.route("/users/<int:user_id>/toggle", methods=("POST",))
@login_required
def toggle_user(user_id):
  db = get_db()
  user = db.execute(
      "SELECT id, username, is_active FROM users WHERE id = ?", (user_id,)
  ).fetchone()
  if user is not None:
    new_status = 0 if user["is_active"] else 1
    db.execute(
        "UPDATE users SET is_active = ? WHERE id = ?", (new_status, user_id)
    )
    db.commit()
    state_label = "activated" if new_status else "deactivated"
    flash(f"User '{user['username']}' {state_label}.", "success")
  return redirect(url_for("index"))


@app.route("/expenses/add", methods=("POST",))
@login_required
def add_expense():
  description = request.form.get("description", "").strip()
  amount_raw = request.form.get("amount", "").strip()
  payer_id = request.form.get("user_id", type=int) or g.user["id"]

  if not description:
    flash("Expense description is required.", "error")
    return redirect(url_for("index"))

  try:
    amount_val = float(amount_raw)
    amount_cents = round(amount_val * 100)
    if amount_cents <= 0:
      raise ValueError("Amount must be positive.")
  except ValueError:
    flash("Please enter a valid positive amount (e.g. 24.50).", "error")
    return redirect(url_for("index"))

  db = get_db()
  payer = db.execute(
      "SELECT id, username FROM users WHERE id = ?", (payer_id,)
  ).fetchone()
  if payer is None:
    flash("Selected user does not exist.", "error")
    return redirect(url_for("index"))

  db.execute(
      "INSERT INTO expenses (user_id, description, amount_cents) VALUES (?, ?,"
      " ?)",
      (payer["id"], description, amount_cents),
  )
  db.commit()
  flash(
      f"Added '{description}' (${amount_cents / 100:.2f}) paid by"
      f" {payer['username']}.",
      "success",
  )
  return redirect(url_for("index"))


@app.route("/expenses/<int:expense_id>/delete", methods=("POST",))
@login_required
def delete_expense(expense_id):
  db = get_db()
  db.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
  db.commit()
  flash("Expense removed.", "success")
  return redirect(url_for("index"))


if __name__ == "__main__":
  port = int(os.environ.get("PORT", 8080))
  app.run(host="0.0.0.0", port=port)

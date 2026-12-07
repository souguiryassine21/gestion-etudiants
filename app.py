import csv
import hmac
import io
import os
import sqlite3
from functools import wraps
from flask import (Flask, render_template, request, redirect, url_for,
                   flash, g, Response, session)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "cle-de-developpement")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")

# Si DATABASE_URL existe (sur Render) : PostgreSQL. Sinon : SQLite en local.
DATABASE_URL = os.environ.get("DATABASE_URL")
USE_PG = bool(DATABASE_URL)

if USE_PG:
    import psycopg
    from psycopg.rows import dict_row
    ERREUR_INTEGRITE = psycopg.IntegrityError
else:
    ERREUR_INTEGRITE = sqlite3.IntegrityError
    DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "etudiants.db")

NIVEAUX = ["L1", "L2", "L3", "M1", "M2"]


def connecter():
    if USE_PG:
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    connexion = sqlite3.connect(DATABASE)
    connexion.row_factory = sqlite3.Row
    return connexion


def sql(requete):
    """SQLite utilise ?, PostgreSQL utilise %s."""
    return requete.replace("?", "%s") if USE_PG else requete


def get_db():
    if "db" not in g:
        g.db = connecter()
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = connecter()
    db.execute(
        """CREATE TABLE IF NOT EXISTS etudiants (
            numero TEXT PRIMARY KEY,
            nom TEXT NOT NULL,
            prenom TEXT NOT NULL,
            email TEXT NOT NULL,
            filiere TEXT NOT NULL,
            niveau TEXT NOT NULL
        )"""
    )
    db.commit()
    db.close()


init_db()


def login_required(vue):
    @wraps(vue)
    def enveloppe(*args, **kwargs):
        if not session.get("admin"):
            flash("Connexion administrateur requise.", "erreur")
            return redirect(url_for("login"))
        return vue(*args, **kwargs)
    return enveloppe


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        utilisateur = request.form.get("utilisateur", "").strip()
        mot_de_passe = request.form.get("mot_de_passe", "")
        if (ADMIN_PASSWORD
                and hmac.compare_digest(utilisateur.encode(), ADMIN_USER.encode())
                and hmac.compare_digest(mot_de_passe.encode(), ADMIN_PASSWORD.encode())):
            session.clear()
            session["admin"] = True
            flash("Connexion réussie.", "succes")
            return redirect(url_for("index"))
        flash("Identifiants incorrects.", "erreur")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Vous êtes déconnecté.", "succes")
    return redirect(url_for("index"))


@app.route("/")
def index():
    q = request.args.get("q", "").strip()
    niveau = request.args.get("niveau", "")

    requete = "SELECT * FROM etudiants WHERE 1=1"
    params = []
    if q:
        requete += (" AND (numero LIKE ? OR nom LIKE ? OR prenom LIKE ?"
                    " OR email LIKE ? OR filiere LIKE ?)")
        params += [f"%{q}%"] * 5
    if niveau:
        requete += " AND niveau = ?"
        params.append(niveau)
    requete += " ORDER BY nom, prenom"

    etudiants = get_db().execute(sql(requete), params).fetchall()
    return render_template("index.html", etudiants=etudiants,
                           q=q, niveau=niveau, niveaux=NIVEAUX)


@app.route("/ajouter", methods=["GET", "POST"])
@login_required
def ajouter():
    if request.method == "POST":
        numero = request.form["numero"].strip()
        nom = request.form["nom"].strip()
        prenom = request.form["prenom"].strip()
        email = request.form["email"].strip()
        filiere = request.form["filiere"].strip()
        niveau = request.form["niveau"]

        if not all([numero, nom, prenom, email, filiere, niveau]):
            flash("Tous les champs sont obligatoires.", "erreur")
            return render_template("formulaire.html", etudiant=request.form,
                                   niveaux=NIVEAUX, modification=False)
        db = get_db()
        try:
            db.execute(
                sql("INSERT INTO etudiants "
                    "(numero, nom, prenom, email, filiere, niveau) "
                    "VALUES (?, ?, ?, ?, ?, ?)"),
                (numero, nom, prenom, email, filiere, niveau),
            )
            db.commit()
            flash("Étudiant ajouté avec succès.", "succes")
            return redirect(url_for("index"))
        except ERREUR_INTEGRITE:
            db.rollback()
            flash("Ce numéro d'étudiant existe déjà.", "erreur")
            return render_template("formulaire.html", etudiant=request.form,
                                   niveaux=NIVEAUX, modification=False)

    return render_template("formulaire.html", etudiant={}, niveaux=NIVEAUX,
                           modification=False)


@app.route("/modifier/<numero>", methods=["GET", "POST"])
@login_required
def modifier(numero):
    db = get_db()
    etudiant = db.execute(
        sql("SELECT * FROM etudiants WHERE numero = ?"), (numero,)
    ).fetchone()
    if etudiant is None:
        flash("Étudiant introuvable.", "erreur")
        return redirect(url_for("index"))

    if request.method == "POST":
        nom = request.form["nom"].strip()
        prenom = request.form["prenom"].strip()
        email = request.form["email"].strip()
        filiere = request.form["filiere"].strip()
        niveau = request.form["niveau"]

        if not all([nom, prenom, email, filiere, niveau]):
            flash("Tous les champs sont obligatoires.", "erreur")
            return render_template("formulaire.html", etudiant=etudiant,
                                   niveaux=NIVEAUX, modification=True)
        db.execute(
            sql("""UPDATE etudiants
                   SET nom = ?, prenom = ?, email = ?, filiere = ?, niveau = ?
                   WHERE numero = ?"""),
            (nom, prenom, email, filiere, niveau, numero),
        )
        db.commit()
        flash("Étudiant modifié avec succès.", "succes")
        return redirect(url_for("index"))

    return render_template("formulaire.html", etudiant=etudiant,
                           niveaux=NIVEAUX, modification=True)


@app.route("/supprimer/<numero>", methods=["POST"])
@login_required
def supprimer(numero):
    db = get_db()
    db.execute(sql("DELETE FROM etudiants WHERE numero = ?"), (numero,))
    db.commit()
    flash("Étudiant supprimé.", "succes")
    return redirect(url_for("index"))


@app.route("/stats")
def stats():
    db = get_db()
    total = db.execute(
        "SELECT COUNT(*) AS total FROM etudiants"
    ).fetchone()["total"]
    par_filiere = db.execute(
        "SELECT filiere, COUNT(*) AS nb FROM etudiants "
        "GROUP BY filiere ORDER BY nb DESC"
    ).fetchall()
    par_niveau = db.execute(
        "SELECT niveau, COUNT(*) AS nb FROM etudiants "
        "GROUP BY niveau ORDER BY niveau"
    ).fetchall()
    return render_template("stats.html", total=total,
                           par_filiere=par_filiere, par_niveau=par_niveau)


@app.route("/export")
@login_required
def export_csv():
    rows = get_db().execute(
        "SELECT * FROM etudiants ORDER BY nom, prenom"
    ).fetchall()
    sortie = io.StringIO()
    writer = csv.writer(sortie, delimiter=";")
    writer.writerow(["Numero", "Nom", "Prenom", "Email", "Filiere", "Niveau"])
    for r in rows:
        writer.writerow([r["numero"], r["nom"], r["prenom"],
                         r["email"], r["filiere"], r["niveau"]])
    return Response(
        "\ufeff" + sortie.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=etudiants.csv"},
    )


if __name__ == "__main__":
    app.run(debug=True)
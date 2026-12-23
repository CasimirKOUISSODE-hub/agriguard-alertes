"""Cherche pourquoi une alerte n'arrive pas par e-mail.

    python scripts/diagnostiquer_alertes.py
    python scripts/diagnostiquer_alertes.py adresse@exemple.com   (un seul producteur)

Il suit le chemin d'une alerte : scan -> alerte -> file d'attente -> envoi.
Il ne modifie rien et n'envoie rien. Il a besoin de SUPABASE_SERVICE_ROLE_KEY dans .env.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402
from app.services.notifications import canaux_disponibles  # noqa: E402
from app.services.supabase_client import SupabaseError  # noqa: E402


def etape(ok, texte, conseil=""):
    print(("  [OK]     " if ok else "  [PROBLÈME] ") + texte)
    if not ok and conseil:
        print("             -> " + conseil)
    return ok


def main():
    filtre_email = (sys.argv[1] if len(sys.argv) > 1 else "").strip().lower()
    app = create_app()
    client = app.extensions.get("supabase")

    print("\n1. Réglages du serveur")
    if client is None:
        etape(False, "Supabase n'est pas configuré.", "Vérifiez SUPABASE_URL et SUPABASE_ANON_KEY dans .env.")
        return 1
    if not etape(client.administration_disponible, "SUPABASE_SERVICE_ROLE_KEY présente",
                 "Ajoutez la clé « service_role » (Supabase > Project Settings > API) dans .env."):
        return 1
    canaux = canaux_disponibles(app.config)
    etape("email" in canaux, "SMTP configuré (SMTP_HOST, SMTP_USER, SMTP_PASSWORD)",
          "Renseignez SMTP_* dans .env puis lancez scripts/tester_email.py.")

    print("\n2. Base de données")
    try:
        notifs = client.lire("notifications", {
            "select": "id,user_id,canal,destinataire,statut,tentatives,erreur,created_at",
            "order": "created_at.desc", "limit": "10"}, service=True)
    except SupabaseError as erreur:
        etape(False, f"Table « notifications » illisible : {erreur.message}",
              "Exécutez supabase/007_temps_reel.sql dans le SQL Editor de Supabase.")
        return 1
    etape(True, "Table « notifications » présente (007 exécuté)")

    alertes = client.lire("alertes", {
        "select": "id,user_id,niveau,titre,created_at", "order": "created_at.desc", "limit": "5"}, service=True)
    etape(bool(alertes), f"{len(alertes)} alerte(s) récente(s) dans la table « alertes »",
          "Aucune alerte n'a été créée : le producteur doit être ABONNÉ au moment du scan, "
          "et la gravité doit être connue (faible, moyenne, élevée, critique).")

    print("\n3. Producteurs abonnés")
    abonnements = client.lire("abonnements", {"select": "user_id,fin", "order": "fin.desc", "limit": "20"}, service=True)
    etape(bool(abonnements), f"{len(abonnements)} abonnement(s) enregistré(s)",
          "Aucun abonnement : sans abonnement, aucune alerte n'est créée.")
    for a in abonnements[:5]:
        print(f"             abonné {a['user_id'][:8]}… jusqu'au {str(a['fin'])[:10]}")

    prefs = client.lire("preferences_alertes", {"select": "*", "limit": "50"}, service=True)
    for p in prefs:
        if filtre_email:
            continue
        if not p["email_actif"]:
            etape(False, f"Producteur {p['user_id'][:8]}… : e-mail DÉSACTIVÉ dans ses préférences",
                  "Il doit cocher « E-mail » dans Alertes (/surveillance/alertes).")
        if p["niveau_min"] == "urgent":
            etape(False, f"Producteur {p['user_id'][:8]}… : niveau minimum = urgent",
                  "Seules les gravités élevée/critique lui envoient un e-mail.")

    print("\n4. File d'envoi (10 dernières notifications)")
    if not notifs:
        etape(False, "La file est vide.",
              "Soit aucune alerte n'a atteint le niveau minimum (par défaut « attention », donc "
              "gravité moyenne ou plus), soit le déclencheur de 007 manque : relancez 007_temps_reel.sql.")
    comptes = {}
    for n in notifs:
        comptes[n["statut"]] = comptes.get(n["statut"], 0) + 1
        ligne = f"{n['created_at'][:16]} {n['canal']:8} -> {n['destinataire']:30} {n['statut']}"
        if n.get("erreur"):
            ligne += f"  ({n['erreur']})"
        print("             " + ligne)
    if comptes.get("en_attente"):
        etape(False, f"{comptes['en_attente']} message(s) EN ATTENTE : personne ne les envoie",
              "Lancez : python envoyer_notifications.py --boucle (et gardez la fenêtre ouverte).")
    if comptes.get("abandonne") or comptes.get("echec"):
        etape(False, "Des messages ont échoué : lisez l'erreur ci-dessus.",
              "Mot de passe d'application Gmail ? Relancez scripts/tester_email.py.")
    if comptes.get("envoye"):
        etape(True, f"{comptes['envoye']} message(s) marqué(s) envoyé(s) : vérifiez aussi les spams.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

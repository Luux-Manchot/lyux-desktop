# Rotation des épingles TLS (`tls_cert_sha256` / `tls_cert_sha256_pins`)

Lors d'un renouvellement du certificat serveur `api.lyux.lan` :

1. **Période de recouvrement (avant bascule)** :
   - Ajouter la nouvelle empreinte SHA-256 à côté de l'ancienne dans `/var/lib/lyux/enrollment-state.json` (`0600`, `root:root`) :
     - soit via `"tls_cert_sha256_pins": ["<ancien_sha256>", "<nouveau_sha256>"]`,
     - soit via `"tls_cert_sha256": "<ancien_sha256>,<nouveau_sha256>"`.
2. **Bascule serveur** :
   - Déployer le nouveau certificat sur Traefik (`lyux-server`). Les postes acceptent les deux empreintes sans coupure de login PAM.
3. **Finalisation** :
   - Retirer `<ancien_sha256>` pour ne conserver que `<nouveau_sha256>`.

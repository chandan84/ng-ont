#!/usr/bin/env bash
# Nightly and read-only: schema snapshot (for drift) + ontology bootstrap, per engine.
# Run it on ONE server or as a scheduled job. Results go to the shared store, so nothing here needs keeping.
# SchemaCrawler flags checked with 18.1. Check the Ontop flags against your installed version.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -f .env ]; then set -a; source .env; set +a; fi
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT; umask 077
day="$(date +%F)"

for ENGINE in ORACLE DB2 PG MSSQL MYSQL; do
  url_var="DB_${ENGINE}_URL"; user_var="DB_${ENGINE}_USER"; pass_var="DB_${ENGINE}_PASS"
  url="${!url_var:-}"; [ -z "$url" ] && continue
  name=$(echo "$ENGINE" | tr 'A-Z' 'a-z')

  # 1. Schema snapshot: tables, columns, keys, comments. The password is read from the environment, not shown in ps.
  schemacrawler --url="$url" --user="${!user_var}" --password:env="$pass_var" \
    --info-level=standard --command=schema \
    --output-format=text --output-file="$work/$name.txt"
  python -m ngont.store put "$work/$name.txt" "snapshots/$name/$day.txt"

  # 2. Ontology + mapping bootstrap (the credentials file lives in a private temp folder and is deleted)
  printf 'jdbc.url=%s\njdbc.user=%s\njdbc.password=%s\n' "$url" "${!user_var}" "${!pass_var}" > "$work/$name.properties"
  ontop bootstrap -p "$work/$name.properties" -b "https://payer.example/db/$name/" \
    -t "$work/$name.owl" -m "$work/$name.obda"

  # 3. OWL -> Turtle with pyoxigraph (fast, Rust)
  python -c "import sys,pyoxigraph as ox; ox.serialize(ox.parse(path=sys.argv[1], format=ox.RdfFormat.RDF_XML), sys.argv[2], ox.RdfFormat.TURTLE)" \
    "$work/$name.owl" "$work/$name.ttl"
  python -m ngont.store put "$work/$name.ttl" "db/$name.ttl"
done

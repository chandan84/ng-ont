#!/usr/bin/env bash
# Nightly and read-only: schema snapshot (for drift) + ontology bootstrap, per engine.
# Check flag names against your installed SchemaCrawler / Ontop versions.
set -euo pipefail
set -a; source .env; set +a
mkdir -p snapshots out

for ENGINE in ORACLE DB2 PG MSSQL MYSQL; do
  url_var="DB_${ENGINE}_URL"; user_var="DB_${ENGINE}_USER"; pass_var="DB_${ENGINE}_PASS"
  url="${!url_var:-}"; [ -z "$url" ] && continue
  name=$(echo "$ENGINE" | tr 'A-Z' 'a-z')

  # 1. Schema snapshot: tables, columns, keys, comments (text is diff-friendly)
  [ -f "snapshots/$name.txt" ] && cp "snapshots/$name.txt" "snapshots/$name.prev.txt"
  schemacrawler --url="$url" --user="${!user_var}" --password="${!pass_var}" \
    --info-level=standard --command=schema \
    --output-format=text --output-file="snapshots/$name.txt"

  # 2. Ontology + mapping bootstrap (credentials file exists only during the call)
  umask 077
  cat > "out/$name.properties" <<EOF
jdbc.url=$url
jdbc.user=${!user_var}
jdbc.password=${!pass_var}
EOF
  ontop bootstrap -p "out/$name.properties" -b "https://payer.example/db/$name/" \
    -t "out/$name.owl" -m "out/$name.obda"
  rm -f "out/$name.properties"

  # 3. OWL -> Turtle with pyoxigraph (fast, Rust)
  python -c "import sys,pyoxigraph as ox; ox.serialize(ox.parse(path=sys.argv[1], format=ox.RdfFormat.RDF_XML), sys.argv[2], ox.RdfFormat.TURTLE)" \
    "out/$name.owl" "out/$name.ttl"
done

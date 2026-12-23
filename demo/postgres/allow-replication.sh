#!/bin/sh
# Lets the comparison replica stream from this server. Demo only.
echo 'host replication all all scram-sha-256' >> "$PGDATA/pg_hba.conf"

#!/usr/bin/env bash
# Verification for chapter 28: the card_notes example exactly as printed (project and instance from .env).
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
hide_project
say "1. create the table";                        py labs/verify/card_notes_1_create.py
say "2. write 40 notes with invented 8-dimension embeddings"; py labs/verify/card_notes_2_write.py
say "3a. the 3 nearest notes of card 1042, question vector written into the SQL"; py labs/verify/card_notes_3_query.py
say "3b. the same, question vector and key prefix as query parameters"; py labs/verify/card_notes_3b_query_param.py || echo "(variant B refused: see the error above)"
say "4. SQL against brute force, 5 questions";    py labs/verify/card_notes_4_exact.py
say "5. delete the table";                        bt deletetable card_notes

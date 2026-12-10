# Common Measure

Common Measure is a local Django and SQLite pilot for collaborative mathematical exposition. The reader opens directly to **The tracial joint spectral measure via the logarithmic mean and the perspective function** (TJSM). The seeded edition is a proof fragment built around the chord example. The accounts, source record and workshop note are fictional demonstration material.

## Install and run

Use Python 3.12 and Node.js with npm. Installation downloads the pinned Django and KaTeX packages. The running demo serves math and fonts locally and needs no service accounts.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci --ignore-scripts
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py seed_demo
.venv/bin/python manage.py runserver 127.0.0.1:3000
```

Open `http://127.0.0.1:3000/`. Re-running `seed_demo` on the same state preserves existing edits and accounts. Set `CM_STATE_DIR` to an empty directory before migrating and seeding if you want a fresh demo alongside your work.

## Five-minute walkthrough

All demo accounts use `chord-demo-2026`. Open separate browser profiles or sign out between roles.

| Account | TJSM role |
| --- | --- |
| `demo-author` | Contributor, Ira Reed |
| `demo-lean` | Contributor, Ren Fen |
| `demo-reviewer` | Reviewer, Noor Alder |
| `demo-editor` | Editor, Ari Lark |
| `demo-director` | Director, Morgan Vale |
| `demo-moderator` | Contributor until appointed by the director |
| `demo-other-editor` | Editor and director of the isolation project only |

1. In **Two measures on one chord**, open **Sources**. Follow the sample citation or related workshop note, then use **Return to passage**.
2. As `demo-author`, deposit an **Explanation or notes** from the lemma’s **Workshop** panel. Use the title “Two chord measures,” enter the fictional creator and rights statement, and upload `examples/chord-explanation-v1.txt`. Append a second version using `examples/chord-explanation-v2.txt`, add a change note, and record permission for adaptation of the fictional deposit. Copy the permanent version 2 URL. As `demo-lean`, deposit `examples/Chord.lean` with relationship **Partial formalization of** the exact second version. State the scope as an affine-chord definition over rationals and record that the transform identity is outside its scope.
3. As `demo-author`, open **Suggest a change** at the lemma and append the text from version 2 to the existing passage. Select the exact version 2 as **Adaptation**, explain the change, preview and submit. As `demo-reviewer`, record a fictional assessment on that proposal revision. As `demo-author`, append `examples/chord-explanation-v3.txt` to the workshop deposit. Reopen the proposal to see that the evidence and review still point to the submitted text and version 2.
4. As `demo-editor`, open **Make editorial decision**, give a reason, preview the submitted text in context and integrate. Follow the new passage’s version 2 credit. From the reader, **Preview release** and freeze local release `0.1`. Edit the live lemma and compare it with **Passage in 0.1**. From the release, **Live passage** returns to the same stable anchor.
5. As a contributor, post a fictional test comment on the workshop deposit. As `demo-director`, use **Project → Project administration** to appoint `demo-moderator`. As the moderator, hide the comment with a reason and restore it. Remove the appointment in the director’s session and retry the moderation page in the moderator’s existing session. The comment actions are visible in the private moderation log, and the live text and release remain intact.

The automated browser walkthrough below runs these steps against disposable state.

## Operate the pilot

- **Passages.** Enter plain text with blank lines between paragraphs. Use `\(…\)` for inline math, `\[…\]` for display equations, and `[[stable-anchor]]` for internal references. Add or reposition passages with the editor’s controls. To retire a passage, edit its existing anchor as a **Notice** and record the reason or link to its new location. History preserves the former text and release snapshots. A restore creates another edition revision.
- **Sources and manuscripts.** Register bibliographic, linked and archived sources with their creators, source date, citation, origin and rights. Record authorization before archiving files and keep the original files verbatim. Enter corrections as later versions so citations continue to resolve to the originals. For an authorized research manuscript, archive the original LaTeX or PDF under **Sources**, then enter reviewed passages in the reader format and cite the exact archive version. Keep the demo fixture separate from the research archive.
- **Workshop.** Deposit independent versions and optional provenance links. Use the relative-path fields or folder picker for a multi-file deposit. For external formalizations, record the repository link and full commit ID. State the theorem, toolchain, dependency revision, assumptions and gaps where available. A check report is a scoped statement by its depositor. The pilot serves original files as downloads and previews text as escaped text.
- **Appointments.** Appointments are additive. For an existing empty-board local project, `.venv/bin/python manage.py bootstrap_founder PROJECT USERNAME` grants both director and editor to the existing account in one transaction. Once a project has a director, use its administration page. The project directory also links to a plain JSON export of the public contribution and edition relationships.
- **Configuration.** Runtime state defaults to `var/`. Keep `CM_STATE_DIR` outside served static files. Default upload limits are 8 files (`CM_MAX_FILES`), 2 MiB per file (`CM_MAX_FILE_BYTES`), and 12 MiB per request (`CM_MAX_REQUEST_BYTES`). Byte limits accept integer values. File downloads are project-scoped and use private generated storage keys. Keep the development server loopback-only.
- **Scope.** The editor is responsible for the mathematics and for checking provenance and reuse permission. KaTeX supports a subset of TeX; the pilot does not import full LaTeX documents or run TeX or Lean on uploads. Release identifiers are local. Before public launch, decide registration and deposit policy, reuse and credit terms, contested-content and removal procedures, and who owns operations and backups. A public deployment needs separate security and accessibility review.

### Back up and restore

Stop the server and other processes writing to the state directory before copying it. Back up the whole directory so the SQLite database and private files come from the same point in time. Treat the archive as private, since it also contains accounts and moderation records.

From the checkout, choose an archive path and a fresh restore directory. The examples use the default state path when `CM_STATE_DIR` is unset.

```sh
# Run with the application stopped
state_dir="${CM_STATE_DIR:-$PWD/var}"
backup="$PWD/../common-measure-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
(umask 077 && tar -C "$state_dir" -czf "$backup" .)
tar -tzf "$backup"

# Restore only a trusted archive into a fresh directory
restore_dir="$(mktemp -d)"
tar -xzf "$backup" -C "$restore_dir"
CM_STATE_DIR="$restore_dir" .venv/bin/python manage.py migrate --noinput
CM_STATE_DIR="$restore_dir" .venv/bin/python manage.py runserver 127.0.0.1:3000
```

Open a known release and download a known attachment after restoring. Compare the manifest and the file’s SHA-256 with the originals before switching to the restored state.

## Tests

```sh
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py test

# Optional browser dependency and a locally installed Chromium
.venv/bin/python -m pip install playwright==1.62.0
CM_CHROMIUM=/usr/bin/chromium .venv/bin/python checks/browser_story.py
```

The Django suite uses a separate test database and temporary uploads. The Chromium check uses disposable state, tests a 375 px viewport and keyboard navigation, runs the editorial and moderation story, restarts the server, exercises competing editorial and appointment changes, and restores a backup containing the database and attachments.

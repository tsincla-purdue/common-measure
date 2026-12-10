# Common Measure

Common Measure is a local Django and SQLite pilot for collaborative mathematical exposition. The reader opens directly to **The tracial joint spectral measure via the logarithmic mean and the perspective function** (TJSM). The seeded edition is a proof fragment built around the chord example. The accounts, source record and workshop note are fictional demonstration material.

## Install and run

Use Python 3.12 and Node.js 18 or later with npm. Keep the `node` executable on the Django server’s PATH and retain `node_modules` at runtime. The lockfile pins KaTeX for browser rendering and server-side validation. The running demo serves math and fonts locally and needs no service accounts.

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
2. As `demo-author`, open the lemma’s **Workshop** panel and choose **Deposit contribution**. Keep the default kind and creator, title the note “Two chord measures,” and explain how clearing fractions gives the reflected denominator. Write a rights statement and submit the text-only note with all three optional sections closed. Append a second version with a change note and authorize reuse for that version. To include a copy of the example explanation, open **Files and links** and attach `examples/chord-explanation-v2.txt`.
3. As `demo-lean`, deposit `examples/Chord.lean` under **Files and links**. Selecting **Lean** opens **Formalization and check report**. State the scope as an affine-chord definition over rationals. Under **Sources and relationships**, choose **Partial formalization of** and the exact second note version. From the lemma’s **Suggest a change** link, propose adding the explanation to the proof and select v2 as an **Adaptation**. As `demo-reviewer`, record a fictional assessment on that proposal revision.
4. As `demo-editor`, make an editorial decision, preview the proposal, and integrate it. Follow Ira’s exact v2 credit, then freeze local release `0.1`. As `demo-reviewer`, propose a punctuation correction without selecting evidence again. Integrate it as the editor and freeze `0.2`. The credits in 0.2 preserve Ira and the first proposer and add the correction author. Compare the releases and use **Live passage** to return to the same anchor.
5. As a contributor, post a fictional test comment on the workshop deposit. As `demo-director`, use **Project → Project administration** to appoint `demo-moderator`. As the moderator, hide the comment with a reason and restore it. Remove the appointment in the director’s session and retry the moderation page in the moderator’s existing session. The comment actions are visible in the private moderation log, and the live text and release remain intact.

The automated browser walkthrough below runs these steps against disposable state.

## Operate the pilot

- **Passages.** Enter plain text with blank lines between paragraphs. Use `\(…\)` for inline math, `\[…\]` for display equations, and `[[stable-anchor]]` for internal references. Add or reposition passages with the editor’s controls. To retire a passage, edit its existing anchor as a **Notice** and record the reason or link to its new location. History preserves the former text and release snapshots. A restore creates another edition revision. Manuscript validation checks the same KaTeX options used in the reader, with errors reported before edits or proposals are saved and before the full edition is frozen. Each expression is capped at 4 KiB. Longer manuscripts are validated in batches of up to 512 expressions and 256 KiB of expression data, with a five-second timeout and a 96 MiB Node.js heap limit per batch. Publication requires every batch to pass. Successful rendering checks syntax and rendering only.
- **Sources and manuscripts.** Register bibliographic, linked and archived sources with their creators, source date, citation, origin and rights. Record authorization before archiving files and keep the original files verbatim. Enter corrections as later versions so citations continue to resolve to the originals. For an authorized research manuscript, archive the original LaTeX or PDF under **Sources**, then enter reviewed passages in the reader format and cite the exact archive version. Keep the demo fixture separate from the research archive.
- **Workshop.** Deposit an independent text-only note, or open the optional sections for files, links, relationships and formalization. Workshop notes use `\(…\)` for inline math and `\[…\]` for equations. A version page links to the saved editions and releases that cite or credit that exact version. For citation-only material, **Write a related note** starts from blank prose with an exact link to the original. Forks and editorial reuse of them require permission from the pinned versions throughout the ancestry. Use the relative-path fields or folder picker for a multi-file deposit. For external formalizations, record the repository link and full commit ID. State the theorem, toolchain, dependency revision, assumptions and gaps where available. A check report is a scoped statement by its depositor. The pilot serves original files as downloads and previews text as escaped text.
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

# Optional screenshots of the contribution form and rendered Workshop note
CM_FORM_SCREENSHOTS=.browser-artifacts CM_NOTE_SCREENSHOTS=.browser-artifacts \
  .venv/bin/python checks/browser_story.py
```

The Django suite uses a separate test database and temporary uploads. The Chromium check uses disposable state, tests keyboard-only note submission at desktop and 375 px widths, opens the optional sections for file deposits and Lean, runs the editorial and moderation story, restarts the server, exercises competing editorial and appointment changes, and restores a backup containing the database and attachments.

---
name: doctor
description: Check that this machine and project have everything the research harness needs (Python, uv, the search model, Lean, LaTeX, AWS) and help fix what is missing. Use when a harness tool fails, after installing the plugin, or when the user asks whether the setup works.
---

1. Run `research-doctor` (add `--online` to also check AWS credentials when the project uses AWS).
2. Report the result in a short list: what is missing and needed, what is optional.
3. For each missing item, the doctor prints the command that fixes it. Ask the user before running any install
   command (they install software on the user's machine); run the ones they approve, then run `research-doctor`
   again and report the new result.
4. The semsearch model download (`uv run --script <plugin>/bin/semsearch setup`) is about 450 MB and needs the
   network once; after that semsearch never uses the network.

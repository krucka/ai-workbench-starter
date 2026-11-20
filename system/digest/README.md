# system/digest/

`weekly.py` summarizes the curator and absorber logs: how many lessons flowed, which knowledge
files changed, what was escalated and why, and what waits in `needs-review/`. It is the owner's
audit view.

```text
python system/digest/weekly.py                    # everything so far, as markdown
python system/digest/weekly.py --since 2026-06-01 # one window
python system/digest/weekly.py --json
```

# Regenerate from the repository root with VHS (https://github.com/charmbracelet/vhs):
#   vhs docs/demo/quickstart.tape
# It needs the tool installed (pip install review-ledger) and writes docs/demo/quickstart.gif.
Output docs/demo/quickstart.gif

Set Shell "bash"
Set FontSize 15
Set Width 1280
Set Height 600
Set Padding 20
Set Framerate 12
Set TypingSpeed 35ms
Set Theme "Builtin Dark"

Hide
Type "export PS1='$ ' && clear"
Enter
Show

Hide
Type "OUT=$(mktemp -d) && clear"
Enter
Show
Type "# Pair one model's findings with a second model's checks (offline)"
Enter
Type 'review-ledger triage triage examples/records/REV-001.findings.md examples/records/CHK-001.checks.md --json "$OUT/triage.json" | sed -n 5p'
Enter
Sleep 2500ms
Type "# What a person has to read, one line each"
Enter
Type `jq -r '(.rows + .new_findings)[] | select(.escalated != []) | "\(.finding_id)  \(.severity)  \(.check // "new")  \(.claim)"' "$OUT/triage.json"`
Enter
Sleep 8s

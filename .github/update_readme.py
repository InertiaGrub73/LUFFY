import difflib
import hashlib
import io
import os
from pathlib import Path
import re
import subprocess
import tokenize

APPLY = os.environ.get('APPLY', 'false').lower() == 'true'
MARKER = '### 📝 Complete TODO List'
NEXT_HEADING = '\n## 🤝 Contributing'
EXPECTED_CHANGED = {'luffy/deepscaler/utils.py', 'luffy/verl/verl/protocol.py'}


def command_output(args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def git_bytes(ref, path):
    result = subprocess.run(['git', 'show', f'{ref}:{path}'], check=True, capture_output=True)
    return result.stdout


def todo_message(comment):
    body = comment.lstrip()[1:].lstrip()
    match = re.match(r'TODO\b\s*', body)
    if not match:
        return None
    message = body[match.end():]
    if message.startswith(':'):
        message = message[1:].lstrip()
    return message.rstrip()


def entries_from_data(data, path):
    entries = []
    try:
        tokens = tokenize.tokenize(io.BytesIO(data).readline)
        for token in tokens:
            if token.type != tokenize.COMMENT:
                continue
            comment = token.string
            if not re.search(r'(?<![A-Za-z0-9_])TODO(?![A-Za-z0-9_])', comment):
                continue
            message = todo_message(comment)
            if message is not None:
                entries.append((path, token.start[0], message))
    except (tokenize.TokenError, IndentationError, SyntaxError, UnicodeDecodeError) as exc:
        print(f'Warning: tokenizer stopped in {path}: {exc}')
    return entries


def entries_for_tree(ref=None):
    if ref is None:
        paths = sorted(str(path).replace(os.sep, '/') for path in Path('.').rglob('*.py') if '.git' not in path.parts)
    else:
        paths = sorted(path for path in command_output(['git', 'ls-tree', '-r', '--name-only', ref]).splitlines() if path.endswith('.py'))
    entries = []
    for path in paths:
        data = Path(path).read_bytes() if ref is None else git_bytes(ref, path)
        entries.extend(entries_from_data(data, path))
    return sorted(entries, key=lambda entry: (entry[0], entry[1]))


def entry_line(entry):
    path, line, message = entry
    return f'- [ ] **{path}:{line}** - {message}'


def parse_baseline(section):
    result = []
    for line in section.splitlines():
        match = re.match(r'^- \[ \] \*\*(.+):([0-9]+)\*\* - (.*)$', line)
        if match:
            result.append((match.group(1), int(match.group(2)), match.group(3)))
    return result


def print_relevant(label, entries):
    print(f'{label}: {len(entries)} TODO entries')
    for entry in entries:
        if entry[0] in EXPECTED_CHANGED:
            print('  ' + entry_line(entry))


readme = Path('README.md').read_text(encoding='utf-8')
if readme.count(MARKER) != 1:
    raise RuntimeError('Expected exactly one Complete TODO List marker')
start = readme.index(MARKER)
end = readme.index(NEXT_HEADING, start)
old_section = readme[start:end]
prefix = readme[:start]
suffix = readme[end:]
baseline = parse_baseline(old_section)
main_entries = entries_for_tree('FETCH_HEAD')
dev_entries = entries_for_tree()

print_relevant('Main scan', main_entries)
print_relevant('Dev scan', dev_entries)
print(f'Baseline README entries: {len(baseline)}')

changed_paths = {path for path in command_output(['git', 'diff', '--name-only', 'FETCH_HEAD', 'HEAD']).splitlines() if path.endswith('.py') and not path.startswith('.github/')}
print('Main-to-dev Python changes: ' + ', '.join(sorted(changed_paths)))
if changed_paths != EXPECTED_CHANGED:
    print('ERROR: unexpected main-to-dev Python change set')
    raise SystemExit(1)

# Keep the baseline exactly for files not changed from main to dev. For the
# changed files, replace their entries with the TODO comments in dev. This
# avoids importing unrelated pre-existing differences between the baseline
# README and a fresh scan of main.
final_entries = [entry for entry in baseline if entry[0] not in changed_paths]
final_entries.extend(entry for entry in dev_entries if entry[0] in changed_paths)
final_entries = sorted(final_entries, key=lambda entry: (entry[0], entry[1]))

baseline_keys = {(path, message): line for path, line, message in baseline}
final_keys = {(path, message): line for path, line, message in final_entries}
removed = [entry for entry in baseline if (entry[0], entry[2]) not in final_keys]
added = [entry for entry in final_entries if (entry[0], entry[2]) not in baseline_keys]
line_updates = []
for path, old_line, message in baseline:
    key = (path, message)
    if key in final_keys and final_keys[key] != old_line:
        line_updates.append((path, old_line, final_keys[key], message))
print('Removed entries:')
for entry in removed:
    print('  ' + entry_line(entry))
print('Added entries:')
for entry in added:
    print('  ' + entry_line(entry))
print('Line updates:')
for path, old_line, new_line, message in line_updates:
    print(f'  {path}:{old_line} -> {new_line} - {message}')

new_section = MARKER + '\n\n' + '\n'.join(entry_line(entry) for entry in final_entries) + '\n'
new_readme = prefix + new_section + suffix
Path('/tmp/README.updated.md').write_text(new_readme, encoding='utf-8')
print(f'Updated README SHA256: {hashlib.sha256(new_readme.encode("utf-8")).hexdigest()}')
print(f'Baseline count {len(baseline)}; final count {len(final_entries)}; removed {len(removed)}; added {len(added)}; line updates {len(line_updates)}')

if APPLY:
    with open('README.md', 'w', encoding='utf-8', newline='') as handle:
        handle.write(new_readme)
    workflow = Path('.github/workflows/update-readme.yml')
    if workflow.exists():
        workflow.unlink()
    script = Path('.github/update_readme.py')
    if script.exists():
        script.unlink()
    print('Applied update and removed temporary dev files')
else:
    print('Dry run only; no files changed')

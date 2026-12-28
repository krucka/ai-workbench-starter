# Working on Windows: notes for agents

Read this before your first shell command on a Windows computer. Each of these has made an agent hang,
or report something that was not so. All were reproduced in December 2026 on Windows 11, with Windows
PowerShell 5.1, PowerShell 7.7, Git Bash (git 2.56) and Python 3.14.

## Know which shell you are in

Windows has three that look alike: Windows PowerShell 5.1 (`powershell.exe`, on every PC), PowerShell 7
(`pwsh`, installed separately) and Git Bash (it comes with git). `$PSVersionTable.PSVersion` tells the
first two apart. In 5.1:

- `&&` and `||` do not exist. Use `if ($LASTEXITCODE -eq 0) { <next command> }`.
- `>` writes UTF-16, `Set-Content` writes the old Windows code page, and `-Encoding utf8` adds a
  byte-order mark. Write text files with your own editing tool or with Python.
- Double quotes inside an argument vanish on the way to a program: `say "hi" now` arrives as
  `say hi now`. Put text that has quotes or several lines in a file and pass the file, for example
  `git commit -F <file>`.
- `curl` is another command under that name. `curl.exe` is the real one.

## What hangs, or stops a program early

- `python - @'...'@` in PowerShell never ends: the text reaches Python as an argument, and Python waits
  for input. Save the script to a file and run that, or pipe it in: `$script | python -`.
- `<program> | Select-Object -First 20` ends the program once 20 lines have come, in the middle of its
  work. Send the output to a file and read the part you need.

## What misleads

- In Git Bash, `<program> | tee log` returns `tee`'s status, so a failed run reads as a success. Check
  `${PIPESTATUS[0]}`. PowerShell keeps the program's own status in `$LASTEXITCODE`.
- Python that prints into a pipe or a file uses the old Windows code page and stops with an error at a
  character such as an arrow. Set `PYTHONUTF8=1` first.
- Git Bash rewrites an argument that starts with a slash: `/E` arrives as `E:/`, and
  `git sparse-checkout set /dir/` rewrites `/dir/` into a path under the Git install directory and
  matches nothing. Put `MSYS_NO_PATHCONV=1` in front of the command (or pass relative paths without
  a leading slash, like `dir/`).
- `python` may only open the Microsoft Store. `AGENTS.md` names the command that works on this computer.

## Local HTTP servers and loopback tests on Windows

- **Drain POST bodies before sending an error response.** In Python's `http.server` on Windows,
  refusing a `POST` request (403, 400, 413) before reading its `Content-Length` bytes causes
  Windows TCP to send a connection reset (`RST`), turning a clean HTTP error into a socket reset
  error in the client. Always read and discard bounded request bodies before writing the error
  response and closing the connection.
- **Ephemeral port exhaustion in loopback test suites.** Rapidly opening and closing hundreds of
  short-lived TCP connections to `127.0.0.1` leaves sockets in `TIME_WAIT` (~120 s by default on
  Windows). Reuse one test server per test class where safe, keep test fixtures concise, and close
  `urllib` response and `HTTPError` objects explicitly so connections release cleanly.

## What is blocked or not found

- PowerShell often does not know `bash`. Git's own is `& "$env:ProgramFiles\Git\bin\bash.exe"`.
- "Running scripts is disabled on this system": a safety setting, often the company's. Do not change it.
  Run the commands themselves, or ask the owner.
- "Filename too long": git stops at 260 characters for a whole path. Run
  `git config core.longpaths true` in the repository (`git clone -c core.longpaths=true` for a new one),
  and keep worktrees near the top of the drive.

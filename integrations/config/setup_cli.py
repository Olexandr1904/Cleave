"""One shell command per setup tool, for an operator's setup session: `python -m integrations.config.setup_cli
<command> ...` prints one JSON object and exits 0 when its "success" is true, 1 otherwise.

  list-repo-skills --provider github --owner acme --repo app --branch main --token-var GITHUB_TOKEN [--env-file .env]
  list-repo-skills --provider gitlab --project-id group/app [--url https://gitlab.example.com] --branch main
                   --token-var GITLAB_TOKEN [--env-file .env]
  write-environment-file --config config-live --project acme --repo app --content-file <path> [--overwrite]

The session that runs a command never sees the token: the command finds it itself, in the process environment
variable named by --token-var or, when that is unset or empty, under the same name in --env-file, and nothing it
prints holds the token or a line of the env file.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from integrations.config import config_tools

_VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class _Refusal(Exception):
    """A command that cannot run; its text is the JSON object's error."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise _Refusal(message)


def read_env_value(path: Path, name: str) -> str | None:
    """The value of `name` in a .env file (`NAME=v` or `export NAME=v`, one pair of matching quotes dropped, `#`
    lines skipped); the last line that sets it wins, as when the file is sourced. None when the file or the name
    is not there. Nothing is put in os.environ."""
    if not path.is_file():
        return None
    value = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, rest = line.partition("=")
        if not sep or key.strip() != name:
            continue
        rest = rest.strip()
        if len(rest) >= 2 and rest[0] == rest[-1] and rest[0] in ("'", '"'):
            rest = rest[1:-1]
        value = rest
    return value


def _parser() -> _Parser:
    parser = _Parser(prog="python -m integrations.config.setup_cli", add_help=False)
    commands = parser.add_subparsers(dest="command", required=True)

    skills = commands.add_parser("list-repo-skills", add_help=False)
    skills.add_argument("--provider", required=True, choices=["github", "gitlab"])
    skills.add_argument("--owner", default="")
    skills.add_argument("--repo", default="")
    skills.add_argument("--project-id", default="")
    skills.add_argument("--url", default="https://gitlab.com")
    skills.add_argument("--branch", required=True)
    skills.add_argument("--token-var", required=True)
    skills.add_argument("--env-file", default=".env")

    environment = commands.add_parser("write-environment-file", add_help=False)
    environment.add_argument("--config", required=True)
    environment.add_argument("--project", required=True)
    environment.add_argument("--repo", required=True)
    environment.add_argument("--content-file", required=True)
    environment.add_argument("--overwrite", action="store_true")
    return parser


def _token(name: str, env_file: str) -> str:
    if not _VARIABLE_NAME.fullmatch(name):
        raise _Refusal("--token-var must be a variable name: letters, digits and underscores, not starting "
                       "with a digit")
    token = os.environ.get(name) or read_env_value(Path(env_file), name)
    if not token:
        raise _Refusal(f"{name} is set neither in the environment nor in {env_file}")
    return token


def _list_repo_skills(args: argparse.Namespace) -> dict[str, Any]:
    if args.provider == "github" and not (args.owner and args.repo):
        raise _Refusal("--provider github needs --owner and --repo")
    if args.provider == "gitlab" and not args.project_id:
        raise _Refusal("--provider gitlab needs --project-id")
    token = _token(args.token_var, args.env_file)
    if args.provider == "github":
        where = {"owner": args.owner, "repo": args.repo}
    else:
        where = {"project_id": args.project_id, "url": args.url}
    return asyncio.run(config_tools.list_repo_skills(args.provider, token, branch=args.branch, **where))


def _write_environment_file(args: argparse.Namespace) -> dict[str, Any]:
    try:
        content = Path(args.content_file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise _Refusal(f"cannot read {args.content_file}: {type(e).__name__}") from None
    try:
        return config_tools.write_environment_file(
            args.config, args.project, args.repo, content, overwrite=args.overwrite,
        )
    except ValueError as e:
        raise _Refusal(str(e)) from None


def main(argv: list[str] | None = None) -> int:
    """Run one command; print one JSON object; 0 when its "success" is true, else 1."""
    try:
        args = _parser().parse_args(argv)
        if args.command == "list-repo-skills":
            result = _list_repo_skills(args)
        else:
            result = _write_environment_file(args)
    except _Refusal as e:
        result = {"success": False, "error": str(e)}
    except Exception as e:  # an exception's text may quote a request header: its class name alone
        result = {"success": False, "error": f"internal error ({type(e).__name__})"}
    print(json.dumps(result))
    return 0 if result.get("success") is True else 1


if __name__ == "__main__":
    sys.exit(main())

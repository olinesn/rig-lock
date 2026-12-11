#!/bin/bash
# Links Claude Code's rig-lock hook (~/.claude/hooks/rig-lock-check.py) to this checkout's copy, so the live hook is
# the one in the repository and ~/.claude/settings.json stays as it is.
#   hooks/install.sh            link it (the file there must be the same as this checkout's, or a link already)
#   hooks/install.sh --check    only say what is there; exit 0 if it is linked to this checkout, 1 if not
#   hooks/install.sh --force    link it even if the file there differs (it is kept, as rig-lock-check.py.bak-<time>)
# HOOK_TARGET names another path to link, for tests.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
src="$here/rig-lock-check.py"
target="${HOOK_TARGET:-$HOME/.claude/hooks/rig-lock-check.py}"
mode=link
case "${1:-}" in
	"") ;;
	--check) mode=check ;;
	--force) mode=force ;;
	*) echo "usage: $0 [--check|--force]" >&2; exit 2 ;;
esac

hosts_note() {
	[ -e "$(dirname "$target")/rig-hosts.txt" ] || echo "note: no rig-hosts.txt beside it, so only the lab machines" \
		"the hook names are judged (README.md, \"The Claude Code hook\")"
}

if [ -L "$target" ] && [ "$(readlink "$target")" = "$src" ]; then
	echo "linked: $target -> $src"
	hosts_note
	exit 0
fi
if [ "$mode" = check ]; then
	if [ -L "$target" ]; then
		echo "not linked here: $target -> $(readlink "$target")"
	elif [ -e "$target" ]; then
		cmp -s "$target" "$src" && same="the same as" || same="different from"
		echo "not linked: $target is a file, $same $src"
	else
		echo "not linked: no $target"
	fi
	exit 1
fi

# The live hook must not follow a checkout that comes and goes: a worktree is removed with its session
if [ "$(git -C "$here" rev-parse --path-format=absolute --git-dir)" != \
	"$(git -C "$here" rev-parse --path-format=absolute --git-common-dir)" ]; then
	echo "refused: $here is in a git worktree, which is removed with its session; run this from the main checkout" >&2
	exit 1
fi

if [ -e "$target" ] || [ -L "$target" ]; then
	if [ ! -L "$target" ] && ! cmp -s "$target" "$src" && [ "$mode" != force ]; then
		echo "refused: $target differs from $src, so linking would drop its changes." >&2
		echo "  diff -u $src $target   then bring them into the repository, or run with --force" >&2
		exit 1
	fi
	bak="$target.bak-$(date +%Y%m%d-%H%M%S)"
	mv "$target" "$bak"
	echo "kept the old one as $bak"
fi
mkdir -p "$(dirname "$target")"
ln -s "$src" "$target"
echo "linked: $target -> $src"
hosts_note

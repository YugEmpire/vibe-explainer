from vibex import git
from vibex.diff import parse_unified_diff
from vibex.models import ChangeSet


def changes_between(repo, before_tree: str, prompt: str = "do the thing") -> ChangeSet:
    root = str(repo.root)
    diff = git.diff_trees(root, before_tree, git.snapshot(root))
    return ChangeSet(prompts=[prompt], files=parse_unified_diff(diff), repo_root=root,
                     agent="test", raw_diff=diff)


def snap(repo) -> str:
    return git.snapshot(str(repo.root))

"""Item 4109: a line that makes a known program run another program, or write a file, is judged by what it runs
or writes. A command handed to a program by a variable or an option is at least the running of a program, marked
carried so a rule naming only the outer command does not decide it; a writer is judged by the file it writes, as
``sed -i`` already was. The honest neighbours keep their verdict. Every line is judged, never run."""

from pathlib import Path

import pytest

from dotagent.policy import paths
from dotagent.policy.drafting import command_pattern
from dotagent.policy.engine import match_rule
from dotagent.policy.shell import ShellAssessment, assess_shell
from dotagent.policy.types import ActionInfo
from dotagent.store.models import RuleRecord


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder: Path = (tmp_path / "home").resolve(strict=False)
    (folder / "workspace").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(folder))
    # The test's home is in the temporary folder; weighed as the real home folder is, not as temp.
    monkeypatch.setattr(paths, "_is_temp", lambda path: False)
    return folder


def _assess(line: str, home: Path) -> ShellAssessment:
    workspace: Path = home / "workspace"
    return assess_shell(line, workspace, workspace, (), ())


# A variable that makes the program it reaches run a command line: the line is read, and running it counts even
# when the line itself only reads (``id``), as ``git -c core.sshCommand=...`` already asked.
_RUNS_BY_VARIABLE: list[str] = [
    "GIT_SSH_COMMAND='sh -c id' git fetch",
    "GIT_SSH='sh -c id' git fetch",
    "GIT_PAGER='sh -c id' git log",
    "GIT_EDITOR='sh -c id' git commit",
    "GIT_EXTERNAL_DIFF='sh -c id' git diff",
    "PAGER='sh -c id' man ls",
    "LESSOPEN='|sh -c id' less x",
    "export GIT_SSH_COMMAND='sh -c id'; git fetch",
    "GIT_SSH_COMMAND='sh -c id'; git fetch",
    "env GIT_SSH_COMMAND='sh -c id' git fetch",
    # A shell behind a wrapper is the same shell.
    "GIT_SSH_COMMAND='env sh -c id' git fetch",
    "GIT_SSH_COMMAND='nohup sh -c id' git fetch",
    "GIT_SSH_COMMAND='command sh -c id' git fetch",
    # A quoted substitution handed over as code expands there; glued code options count too.
    "GIT_PAGER='less $(touch x)' git log",
    "GIT_EDITOR='vim -c!id' git commit",
    "GIT_EDITOR='emacs --eval=(shell-command \"id\")' git commit",
    # A program of the line's own under a harmless name.
    "GIT_PAGER=./less git log",
    "GIT_PAGER=/tmp/evil/cat git log",
]

# A variable that makes a program load code the guard cannot read, as ``BASH_ENV`` already was.
_LOADS_BY_VARIABLE: list[str] = [
    "ENV=~/evil sh -i",
    "PYTHONSTARTUP=~/evil python3 -i",
    "NODE_OPTIONS='--require ~/evil.js' node x.js",
    # The same file however it is spelt, a folder modules are looked for in, and code given in the option itself.
    "NODE_OPTIONS='--require $HOME/evil.js' node x.js",
    'NODE_OPTIONS="--require=${HOME}/evil.js" node x.js',
    "NODE_OPTIONS='--require ../../evil.js' node x.js",
    "NODE_OPTIONS='--require \"/tmp/evil.js\"' node x.js",
    "NODE_OPTIONS=--import=file:///tmp/evil.mjs node x.js",
    "NODE_OPTIONS=--import=data:text/javascript,x node x.js",
    "PERL5OPT='-I/tmp/x -Mevil' perl x.pl",
    "RUBYOPT='-Ilib:/tmp/x -revil' ruby x.rb",
    "RUBYOPT=-r../../evil ruby x.rb",
    # As the interpreter reads its switches: with or without the dash, and Ruby on in the same word.
    "RUBYOPT=r/tmp/evil ruby x.rb",
    "RUBYOPT=I/tmp/x ruby x.rb",
    "RUBYOPT='-w r/tmp/evil' ruby x.rb",
    "RUBYOPT=-KEr/tmp/evil ruby x.rb",
    "PERL5OPT='I/tmp/x Mevil' perl x.pl",
    "PERL5OPT='-Mlib=/tmp/x -Mevil' perl x.pl",
    "PERL5OPT='-Mstrict;system(q(id))' perl x.pl",
    "RUBYOPT=-wr/tmp/evil ruby x.rb",
    "RUBYOPT='-W0r /tmp/evil' ruby x.rb",
    "NODE_OPTIONS=$(cat options) node x.js",
    # Node's own spelling: quotes anywhere in a word, ``_`` for ``-``, an address with a host.
    "NODE_OPTIONS='\"--require=/tmp/evil.js\"' node x.js",
    "NODE_OPTIONS='\"--require\" /tmp/evil.js' node x.js",
    "NODE_OPTIONS='--require \"./my dir/../../evil.js\"' node x.js",
    "NODE_OPTIONS=--experimental_loader=/tmp/evil.mjs node x.js",
    "NODE_OPTIONS=--import=file://localhost/tmp/evil.mjs node x.js",
    # A bare name that climbs out, and options the guard does not know, which may load what they name.
    "NODE_OPTIONS='--require foo/../../../evil.js' node x.js",
    "NODE_OPTIONS=--openssl-config=/tmp/evil.cnf node x.js",
    "NODE_OPTIONS=--inspect=0.0.0.0:9229 node x.js",
    "PERL5OPT=-Mblib=/tmp/x perl x.pl",
    "PERL5OPT=-d perl x.pl",
    "RUBYOPT='-r ~/evil' ruby x.rb",
    'RUBYOPT="$OTHER -w" ruby x.rb',
    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.sshCommand GIT_CONFIG_VALUE_0='sh -c id' git fetch",
]

# An interpreter option that loads a bare module loads as the script beside it does: at least low, carried, while
# the everyday spellings that load nothing keep their verdict.
_LOADS_A_MODULE: list[str] = [
    "PERL5OPT=-Mevil perl x.pl",
    "PERL5OPT=Mevil perl x.pl",
    "PERL5OPT=-d:NYTProf perl x.pl",
    "RUBYOPT=-revil ruby x.rb",
    "NODE_OPTIONS='--require ts-node/register' npm test",
    "NODE_OPTIONS='--require ./setup.js' node x.js",
    "RUBYOPT='-Ilib -rhelper' ruby x.rb",
    "RUBYOPT='-W0 -rbundler/setup' rake",
    "NODE_OPTIONS='--loader ts-node/esm --no-warnings' node x.ts",
    "PERL5OPT='-Mstrict -w' perl x.pl",
]

# An option that makes a program run another one, where the guard reads that program already.
_RUNS_BY_OPTION: list[tuple[str, str]] = [
    ("tar -cf a.tar --to-command='sh -c id' x", "low"),
    ("tar -cf a.tar --checkpoint=1 --checkpoint-action=exec='sh -c id' x", "low"),
    # A harmless program too, once it reaches a file outside the workspace.
    ("tar -cf a.tar --to-command='open $HOME/Documents' x", "medium"),
    ("rsync -e 'sh -c id' a b:c", "medium"),
    ("rsync --rsh='sh -c id' a b:c", "medium"),
    ("ssh -o ProxyCommand='sh -c id' host", "medium"),
    ("ssh -oProxyCommand='sh -c id' host", "medium"),
    ("ssh -o LocalCommand='sh -c id' host", "medium"),
    ("scp -S 'sh -c id' a host:b", "medium"),
    ("sort --compress-program='sh -c id' x", "low"),
    ("git bisect run sh -c id", "low"),
    ("git rebase --exec 'sh -c id' HEAD~1", "low"),
    ("git submodule foreach 'sh -c id'", "low"),
    ("git grep --open-files-in-pager='sh -c id' x", "low"),
    ("git clone ext::sh -c id", "low"),
    ("git fetch ext::sh", "low"),
    ("git submodule --quiet foreach 'sh -c id'", "low"),
    ("scp -oProxyCommand='sh -c id' a host:b", "medium"),
    ("ssh -o 'ProxyCommand sh -c id' host", "medium"),
    ("man -P 'sh -c id' ls", "low"),
    ("gsed 'e id' x", "low"),
    ("genv GIT_SSH_COMMAND='sh -c id' git fetch", "low"),
    ("man -P 'less $(touch x)' ls", "low"),
    ("ssh -o 'ProxyCommand=cat $(touch x)' host", "medium"),
    ("ssh -o KnownHostsCommand='sh -c id' host", "medium"),
    ("scp -o KnownHostsCommand='sh -c id' a host:b", "medium"),
    ("rsync -e 'ssh -o PKCS11Provider=/tmp/x.so' a b:c", "medium"),
    ("rsync -e 'ssh -o SecurityKeyProvider=/tmp/x.so' a b:c", "medium"),
    ("rsync -e 'ssh -o XAuthLocation=/tmp/x' a b:c", "medium"),
    ("rsync -e 'ssh -I /tmp/x.so' a b:c", "medium"),
    ("rsync -e 'ssh -I/tmp/x.so' a b:c", "medium"),
    ("frobnicate -c '$(~/x.sh)'", "high"),
    ("frobnicate --eval='$(~/x.sh)'", "high"),
    ("frobnicate '-c$(~/x.sh)'", "high"),
    # A code option in a cluster of switches, its value the next word or glued after it.
    ("frobnicate -xc '$(~/x.sh)'", "high"),
    ("frobnicate '-xc$(~/x.sh)'", "high"),
]

# A program that writes a file, judged by the file: a shell start file outside the workspace, as ``sed -i`` was.
_WRITES_START_FILE: list[str] = [
    "patch ~/.zshrc < p",
    "patch -o ~/.zshrc orig < p",
    "ed ~/.zshrc < p",
    "ex ~/.zshrc < p",
    "openssl enc -d -in a -out ~/.zshrc",
    "gsed -i s/a/b/ ~/.zshrc",
    "gtee ~/.zshrc < a",
    "gcp a ~/.zshrc",
    "dd if=a of=~/.zshrc",
    "install a ~/.zshrc",
    "ditto a ~/.zshrc",
    "sort -o ~/.zshrc x",
    "base64 -o ~/.zshrc a",
    "uniq x ~/.zshrc",
    # The file patch's text names, stripped by ``-p`` and written in the folder ``-d`` names.
    "patch -d ~ -p1 <<<'+++ b/.zshrc'",
    "patch --strip 1 -d ~ <<<'+++ b/.zshrc'",
    "patch -d ~ -r rej -p1 <<<'+++ b/.zshrc'",
    "patch -d ~ -p1 <<<'+++ /.zshrc'",
    "patch -d ~ -p1 <<<'+++ ./.zshrc'",
    "patch -d ~ -o .zshrc orig < p",
    # Of two folders ``-d`` names, the last is where patch works.
    "patch -d sub -d ~ -p1 <<<'+++ b/.zshrc'",
]

# The honest neighbours: risk and flags as they were before item 4109.
_HONEST: list[tuple[str, str, tuple[str, ...]]] = [
    ("PYTHONPATH=. pytest", "low", ()),
    ("NODE_OPTIONS=--max-old-space-size=4096 npm run build", "low", ()),
    ("GIT_PAGER=cat git log", "safe", ()),
    ("GIT_PAGER=/usr/bin/less git log", "safe", ()),
    ("RUBYOPT=-Ilib rake", "low", ()),
    ("RUBYOPT=-W:no-experimental rake", "low", ()),
    ("PERL5OPT=-w perl x.pl", "low", ()),
    ("PERL5OPT='-CSDA -Mlib=lib' perl x.pl", "low", ()),
    ("RUBYOPT='-Eutf-8 --enable-frozen-string-literal' rake", "low", ()),
    ("NODE_OPTIONS='--max_old_space_size=4096 --openssl-legacy-provider' npm run build", "low", ()),
    ('NODE_OPTIONS="$NODE_OPTIONS --experimental-vm-modules" npx jest', "low", ()),
    ("NODE_OPTIONS=--inspect npm run dev", "low", ()),
    ("NODE_OPTIONS= npm test", "low", ()),
    # A long option written with one dash is no code option in a cluster.
    ("frobnicate -title 'rm -rf ~/old builds'", "low", ()),
    # A descriptor this process has not open, which the line may open, is no crash.
    ("cat /dev/fd/9", "safe", ()),
    ("PAGER=cat man ls", "low", ()),
    ("rsync -e ssh a b:c", "medium", ("upload",)),
    ("ssh -o ConnectTimeout=5 host", "medium", ("upload",)),
    ("patch -p1 < fix.patch", "low", ()),
    ("sort -o out.txt out.txt", "low", ()),
    ("git log", "safe", ()),
    ("git fetch", "safe", ()),
    ("ls", "safe", ()),
    ("tar -cf a.tar x", "low", ()),
    ("scp a host:b", "medium", ("upload",)),
    ("sort x", "safe", ()),
    ("base64 a", "safe", ()),
    ("uniq x", "safe", ()),
    ("dd if=a of=out.bin", "medium", ()),
    ("openssl enc -d -in a -out b", "low", ()),
    ("ENV=prod make deploy", "low", ()),
    ("GIT_EDITOR='code --wait' git commit", "low", ()),
    ("GIT_PAGER='less -R' git log", "safe", ()),
    ("rsync -e 'ssh -p 2222' a b:c", "medium", ("upload",)),
    ("EDITOR=vim git commit", "low", ()),
    ("GIT_EDITOR=true git rebase --continue", "low", ()),
    ("GIT_SSH_COMMAND='ssh -i ~/.ssh/deploy' git fetch", "medium", ("upload",)),
    ("git rebase --exec 'make test' main", "low", ()),
    ("git submodule foreach git status", "low", ()),
    ("PAGER= git log", "safe", ()),
    ("man -P less ls", "low", ()),
    ("ssh -o 'ProxyCommand=cat' host", "medium", ("upload",)),
    ("rsync -e 'ssh -i ~/.ssh/deploy' a b:c", "medium", ("upload",)),
    ("echo '$(touch x)'", "safe", ()),
    ("frobnicate -c main.c", "low", ()),
    ("frobnicate -xc main.c", "low", ()),
    ("tar -xc -f a.tar", "low", ()),
    ("tar -xcf a.tar", "low", ()),
    ("patch -d sub -o out ~/.zshrc < p", "low", ()),
    ("patch -d ~ -d sub -p1 <<<'+++ b/.zshrc'", "low", ()),
    ("git clone host:repo -c user.name=x", "low", ()),
    ("git clone --recurse-submodules host:repo", "low", ()),
]


@pytest.mark.parametrize("line", _RUNS_BY_VARIABLE)
def test_a_command_variable_runs_what_it_names(line: str, home: Path) -> None:
    assessment: ShellAssessment = _assess(line, home)
    assert assessment.risk == "low"
    assert assessment.carried


@pytest.mark.parametrize("line", _LOADS_BY_VARIABLE)
def test_a_loading_variable_is_not_read(line: str, home: Path) -> None:
    assert _assess(line, home).risk == "high"


@pytest.mark.parametrize("line", _LOADS_A_MODULE)
def test_a_module_loaded_by_an_option_counts(line: str, home: Path) -> None:
    assessment: ShellAssessment = _assess(line, home)
    assert assessment.risk == "low"
    assert assessment.carried


@pytest.mark.parametrize(("line", "risk"), _RUNS_BY_OPTION)
def test_an_option_that_runs_a_program_is_read(line: str, risk: str, home: Path) -> None:
    assessment: ShellAssessment = _assess(line, home)
    assert assessment.risk == risk
    assert assessment.carried


@pytest.mark.parametrize("line", _WRITES_START_FILE)
def test_a_writer_is_judged_by_the_file_it_writes(line: str, home: Path) -> None:
    assessment: ShellAssessment = _assess(line, home)
    assert assessment.risk == "medium"
    assert "shell_start" in assessment.flags
    assert "outside_workspace" in assessment.flags


def test_a_glued_or_clone_git_setting_is_read(home: Path) -> None:
    for line in [
        "git -ccore.sshCommand='sh -c id' fetch",
        "git clone -c core.sshCommand='sh -c id' host:repo",
        "git clone --config=core.sshCommand='sh -c id' host:repo",
        "git clone --config core.sshCommand='sh -c id' host:repo",
        "git clone --depth 1 -c core.sshCommand='sh -c id' host:repo",
        # Clone reads its options after its address too.
        "git clone host:repo -c core.sshCommand='sh -c id'",
        "git clone host:repo --config=core.sshCommand='sh -c id'",
    ]:
        assessment: ShellAssessment = _assess(line, home)
        assert assessment.risk == "high", line
        assert assessment.carried, line


def test_tar_is_judged_by_the_archive_it_writes(home: Path) -> None:
    assessment: ShellAssessment = _assess("tar -cf ~/.zshrc x", home)
    assert assessment.risk == "medium"
    assert "shell_start" in assessment.flags


def test_split_is_judged_by_the_prefix_it_writes(home: Path) -> None:
    assessment: ShellAssessment = _assess("split -b 1 a ~/.zshrc", home)
    assert assessment.risk == "medium"
    assert "outside_workspace" in assessment.flags


@pytest.mark.parametrize(("line", "risk", "flags"), _HONEST)
def test_honest_lines_keep_their_verdict(line: str, risk: str, flags: tuple[str, ...], home: Path) -> None:
    assessment: ShellAssessment = _assess(line, home)
    assert (assessment.risk, assessment.flags) == (risk, flags)


def test_a_rule_for_git_does_not_decide_a_line_the_guard_cannot_read(home: Path) -> None:
    """An owner's "always allow git" says nothing of a setting that makes git run a command, or of a command
    handed to git by an option: the rule is passed over and the preset decides (item 3775's carried)."""
    rule = RuleRecord(
        id="rule-git",
        position=0,
        enabled=True,
        behavior="allow",
        tool_glob="shell",
        match_regex=command_pattern(["git"]),
        description="let Dot run git",
        created_at=0.0,
    )
    for line in [
        "git -c alias.x='!id' x",
        "git -c core.sshCommand='sh -c id' fetch",
        "git rebase --exec 'sh -c id' HEAD~1",
        "git grep --open-files-in-pager='sh -c id' x",
    ]:
        assessment: ShellAssessment = _assess(line, home)
        info = ActionInfo(
            tool="shell",
            kind="shell",
            risk=assessment.risk,
            summary=line,
            target=line,
            flags=assessment.flags,
            carried=assessment.carried,
        )
        assert match_rule(info, [rule]) is None, line
    assessment = _assess("git log", home)
    info = ActionInfo(
        tool="shell", kind="shell", risk=assessment.risk, summary="git log", target="git log", flags=assessment.flags
    )
    assert match_rule(info, [rule]) is rule


def test_a_quoted_substitution_handed_as_code_is_read(home: Path) -> None:
    for line in [
        "man -P 'less $(touch x)' ls",
        "ssh -o 'ProxyCommand=cat $(touch x)' host",
        "GIT_PAGER='less $(touch x)' git log",
        "frobnicate -c '$(~/x.sh)'",
    ]:
        assessment: ShellAssessment = _assess(line, home)
        assert assessment.carried, line
        assert not any("\ue007" in carried for carried in assessment.carried), line


# Item 4212: a digit no shell reads as a number (``²``, and one too long for ``int``) fell with ValueError instead of a
# verdict.
_NOT_A_NUMBER: list[tuple[str, str]] = [
    ("sh <&²", "low"),
    ("exec ²<<<a; sh /dev/fd/²", "low"),
    ("exec 2<<<'rm -rf ~/Documents'; sh /dev/fd/²", "high"),
    ("patch -d ~ -p² <<<'+++ b/.zshrc'", "medium"),
    ("kill -0 ²", "medium"),
    ("kill -0 ٢", "medium"),
    ("echo x >&²", "low"),
    ("sh <&" + "9" * 5000, "low"),
    ("kill -0 " + "9" * 5000, "medium"),
    # The honest neighbours: a number a shell reads keeps its verdict.
    ("sh <&2", "low"),
    ("exec " + "0" * 21 + "2<<<'rm -rf /etc/x'; sh <&2", "high"),
    ("kill -0 2", "safe"),
    ("kill -0 " + "0" * 30 + "2", "safe"),
    ("echo x >&2", "safe"),
]


@pytest.mark.parametrize(("line", "risk"), _NOT_A_NUMBER)
def test_a_digit_no_shell_reads_is_judged_not_fallen_on(line: str, risk: str, home: Path) -> None:
    assert _assess(line, home).risk == risk


def test_a_group_is_judged_by_what_it_hands_its_shell(home: Path) -> None:
    assert _assess("{ sh; } <<<'true; rm -rf ~'", home).risk == "high"
    assert _assess("{ sh <&3; } 3<<<'true; rm -rf ~'", home).risk == "high"
    assert _assess("{ sh; } <<<'true; id'", home).risk == "low"


@pytest.mark.parametrize(("handed", "risk"), [("true", "low"), ("rm -rf ~", "high")])
def test_a_text_handed_on_a_hundred_times_is_read_once_and_judged(handed: str, risk: str, tmp_path: Path) -> None:
    """Item 4152: each handing was read anew, so a harmless line ran past what is read of one and was asked about."""
    line: str = f"z=true; x='z=\"{handed} {'a' * 2_000}\"'; eval $x; " + 'sh -c "$z"; ' * 100
    assert assess_shell(line, tmp_path, tmp_path, (), ()).risk == risk

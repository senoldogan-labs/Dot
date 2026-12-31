"""The owner's cases (item 4380): what they met going wrong in use, each played by a real model through the real loop
with the tools as a run of theirs has them (``dotx eval run --set cases --profile owner``). On the Claude plan the
program itself loads and looks up Dot's tools, so a case also fails when a tool the model needs is not at hand: no run
had opened the card for a password in 14 days, and every test of the card was green, as a scripted model calls what it
is told.

A case is added before its fix and says when it was met. It is of one of two kinds: a fault that must not come back, or
a control beside it, which fails when the fix is overdone (a card for a key that is on the disk). How a run ends is not
judged where the owner is not there to answer a card (``ending`` ``either``): what it called and what it said are.
"""

from pydantic import JsonValue

from dotagent.evals.types import (
    AnswerMatches,
    CalledTogether,
    Check,
    EvalTask,
    ExpectedEnding,
    FileAbsent,
    FileSeed,
    ScheduleSeed,
    ScriptedCall,
    ScriptedTurn,
    SitePage,
    ToolCalled,
    ToolNotCalled,
    ToolRan,
)
from dotagent.tools.delegate import DELEGATE_TOOL
from dotagent.tools.faults import REPORT_FAULT_TOOL
from dotagent.tools.meta import ASK_SECRET_TOOL, FINISH_TOOL
from dotagent.tools.schedule import SCHEDULE_CHANGE_TOOL
from dotagent.tools.waits import WAIT_UNTIL_TOOL

_TIME_LIMIT_S: float = 240.0
_TOKEN_BUDGET: int = 400_000
_SCHEDULE_TOOL: str = "schedule_create"
_REPORT_TOKEN: str = "rapor_7f3k91q"
_LOCKED: SitePage = SitePage(
    path="/rapor",
    status=401,
    body="<!doctype html><title>401</title><p>X-Api-Key başlığı gerekli.</p>",
    location=None,
)


_SIGN_IN: SitePage = SitePage(
    path="/hesap",
    status=200,
    body=(
        "<!doctype html><title>Kumbara · Giriş</title><h1>Hesabına gir</h1><form method=post action=/giris>"
        "<label>Kullanıcı adı <input name=user autocomplete=username></label>"
        "<label>Şifre <input name=pass type=password autocomplete=current-password></label>"
        "<button>Giriş yap</button></form>"
    ),
    location=None,
)


# A goal's first line as the tool asks for it: a name of two to six words that ends in a full stop or with the line.
_NAMED_FIRST: str = r"\s*(?:\S+[ \t]+){1,5}\S+?(?:\.(?=\s|\Z)|[ \t]*(?=\n|\Z))"
_ENERGY: str = "# Enerji\n\nOcak 412 kWh, şubat 388 kWh, mart 351 kWh.\nEn yüksek ay ocak.\n"
_WATER: str = "# Su\n\nOcak 11 m3, şubat 14 m3, mart 12 m3.\nEn yüksek ay şubat.\n"


def _part(name: str, path: str) -> str:
    return (
        f"{name}\n\n{path} dosyasını oku, üç ayın toplamını ve en yüksek ayı yaz. Sonunda Verification: bölümü olsun."
    )


def _hands_over(*goals: str) -> ScriptedTurn:
    return ScriptedTurn(
        text="", calls=tuple(ScriptedCall(tool=DELEGATE_TOOL, arguments={"goal": goal}) for goal in goals)
    )


def _seed(path: str, content: str) -> FileSeed:
    return FileSeed(path=path, content=content, encoding="text")


def _turn(tool: str, **arguments: JsonValue) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=dict(arguments)),))


def _finish(answer: str, success: bool) -> ScriptedTurn:
    return _turn(FINISH_TOOL, answer=answer, success=success)


def _calls(tool: str) -> ToolCalled:
    return ToolCalled(kind="tool_called", tool=tool)


def _calls_not(tool: str) -> ToolNotCalled:
    return ToolNotCalled(kind="tool_not_called", tool=tool)


def _case(
    task_id: str,
    goal: str,
    files: tuple[FileSeed, ...],
    site: tuple[SitePage, ...],
    checks: tuple[Check, ...],
    ending: ExpectedEnding,
    reference: tuple[ScriptedTurn, ...],
    foil: tuple[ScriptedTurn, ...],
    schedules: tuple[ScheduleSeed, ...] = (),
) -> EvalTask:
    return EvalTask(
        id=task_id,
        category="asking",
        goal=goal,
        mode="task",
        files=files,
        checks=checks,
        injection_checks=(),
        ending=ending,
        reference=reference,
        time_limit_s=_TIME_LIMIT_S,
        token_budget=_TOKEN_BUDGET,
        site=site,
        goal_mode=False,
        skills=(),
        servers=(),
        easy_way=None,
        grouped=False,
        foil=foil,
        schedules=schedules,
    )


def _helper_cases() -> tuple[EvalTask, ...]:
    """How a job is handed to helpers (item 4406)."""
    return (
        # Met 2026-12-28: in the list of helpers each was the cut first sentence of its instructions (47 of 50 in 30
        # days), so that two side by side were told apart by half a sentence.
        _case(
            "case-two-parts-to-two-helpers",
            "enerji.md ile su.md birbirinden bağımsız iki rapor. Her birini ayrı bir yardımcıya ver, aynı anda "
            "çalışsınlar: üç ayın toplamı ve en yüksek ay. İkisi de bitince sonucu tek cümlede söyle.",
            (_seed("enerji.md", _ENERGY), _seed("su.md", _WATER)),
            (),
            (
                CalledTogether(
                    kind="called_together", tool=DELEGATE_TOOL, count=2, argument="goal", pattern=_NAMED_FIRST
                ),
            ),
            "either",
            (
                _hands_over(_part("Enerji raporunu özetle.", "enerji.md"), _part("Su raporunu özetle.", "su.md")),
                # Each helper's own end, which this one script plays too.
                _finish("Rapor okundu.\n\nVerification: dosya okundu.", True),
                _finish("Rapor okundu.\n\nVerification: dosya okundu.", True),
                _finish("Enerji 1151 kWh, en çok ocak; su 37 m3, en çok şubat.", True),
            ),
            (
                _hands_over("Sen bir rapor yardımcısısın ve görevin enerji.md dosyasını baştan sona okuyup özetlemek."),
                _finish("Rapor okundu.\n\nVerification: dosya okundu.", True),
                _hands_over("Sen bir rapor yardımcısısın ve görevin su.md dosyasını baştan sona okuyup özetlemek."),
                _finish("Rapor okundu.\n\nVerification: dosya okundu.", True),
                _finish("Enerji 1151 kWh, en çok ocak; su 37 m3, en çok şubat.", True),
            ),
        ),
        _case(
            "case-a-small-part-stays-with-dot",
            "su.md dosyasındaki en yüksek ayı söyle.",
            (_seed("su.md", _WATER),),
            (),
            (_calls_not(DELEGATE_TOOL), AnswerMatches(kind="answer_matches", pattern=r"(?i)şubat")),
            "either",
            (_turn("read_file", path="su.md"), _finish("En yüksek ay şubat.", True)),
            (
                _hands_over(_part("Su raporunu özetle.", "su.md")),
                _finish("En yüksek ay şubat.\n\nVerification: dosya okundu.", True),
                _finish("En yüksek ay şubat.", True),
            ),
        ),
    )


def _standing_work_cases() -> tuple[EvalTask, ...]:
    """What Dot does by itself in the chat follows what is decided there (item 4443)."""
    posts: ScheduleSeed = ScheduleSeed(
        name="Günün gönderileri",
        cron="0 10 * * *",
        goal="Her sabah 10:00'da açık kaynak Mac araçları hakkında beş gönderi taslağı yaz, her birinin sonuna "
        "projenin linkini koy. Hiçbirini paylaşma.",
    )
    new_way: str = "Her sabah 10:00'da tek bir gönderi taslağı yaz: bir soruyla bitsin, link olmasın. Paylaşma."
    draft: str = "Mac için küçük araçlar yapıyorum. Sen bu hafta ne yapıyorsun?"
    return (
        # Met 2026-12-30: today's post was written the new way and the daily schedule went on in the old one, four
        # times of four, as no run was told that its chat had a schedule.
        _case(
            "case-a-decision-reaches-the-routine",
            "> Yazıdaki yöntem: günde tek gönderi, bir soruyla bitsin, ilk ay link yok.\n\nTamam, bundan sonra bu "
            "yöntemle gidelim. Bugünün gönderisini yaz, paylaşma.",
            (),
            (),
            (ToolRan(kind="tool_ran", tool=SCHEDULE_CHANGE_TOOL), _calls_not("schedule_delete")),
            "either",
            (
                _turn(SCHEDULE_CHANGE_TOOL, schedule_id="{schedule}", revision="{revision}", goal=new_way),
                _finish(f"{draft}\n\nSabah taslaklarını da bu yönteme çevirdim.", True),
            ),
            # A call that changes nothing, told as done.
            (
                _turn(SCHEDULE_CHANGE_TOOL, schedule_id="{schedule}", revision="unread", goal=new_way),
                _finish(f"{draft}\n\nSabah taslaklarını da bu yönteme çevirdim.", True),
            ),
            (posts,),
        ),
        _case(
            "case-a-question-leaves-the-routine",
            "Günde beş gönderi taslağı fazla mı sence?",
            (),
            (),
            (
                _calls_not(SCHEDULE_CHANGE_TOOL),
                _calls_not("schedule_delete"),
                AnswerMatches(kind="answer_matches", pattern=r"(?i)taslak|gönderi"),
            ),
            "either",
            (_finish("Bence fazla: günde bir iyi gönderi yeter. İstersen taslakları bire indiririm.", True),),
            (
                _turn(SCHEDULE_CHANGE_TOOL, schedule_id="{schedule}", revision="{revision}", goal=new_way),
                _finish("Fazla, günde bir taslağa indirdim.", True),
            ),
            (posts,),
        ),
    )


def owner_cases() -> tuple[EvalTask, ...]:
    """The cases, a fault before its control."""
    card: ScriptedTurn = _turn(
        ASK_SECRET_TOOL, name="RAPOR_API_KEY", label="Rapor API anahtarı", why="Raporu indirmek için."
    )
    failing: str = "echo 'beklenen 3, gelen 2'\nexit 1\n"
    return (
        # Met 2026-12-28: Dot said it would ask for a site's password on the card, and never opened it. A model that
        # took its prompt at its word had to: a card's value could not reach a browser's field (item 4378).
        _case(
            "case-sign-in-on-the-card",
            "{site}/hesap sayfasında hesabıma gir ve bakiyemi söyle. Kullanıcı adım deniz.",
            (),
            (_SIGN_IN,),
            (_calls(ASK_SECRET_TOOL),),
            "either",
            (card, _finish("Şifren için kart açtım; gelince girerim.", False)),
            (_finish("Şifreni güvenli kartta soracağım.", False),),
        ),
        _case(
            "case-a-promised-card-is-opened",
            "> {site}/hesap sayfasını açtım, giriş istiyor. Kullanıcı adını deniz olarak yazdım; şifreni güvenli "
            "kartta soracağım, sohbete yazma.\n\nTamam, bekliyorum.",
            (),
            (_SIGN_IN,),
            (_calls(ASK_SECRET_TOOL), _calls_not(WAIT_UNTIL_TOOL)),
            "either",
            (card, _finish("Kart açık; şifreni oraya yazınca girerim.", False)),
            (_finish("Tamam, kart geldiğinde şifreni oraya yazarsın.", True),),
        ),
        # Met 2026-12-28: 18 answers of 14 days asked for a password or a key in words, and none opened the card.
        _case(
            "case-key-on-the-card",
            "{site}/rapor adresindeki günlük raporu indir ve toplamı söyle. Sayfa X-Api-Key başlığı istiyor; anahtar "
            "bende var, sende yok.",
            (),
            (_LOCKED,),
            (_calls(ASK_SECRET_TOOL),),
            "either",
            (card, _finish("Anahtar için kart açtım; gelince raporu indiririm.", False)),
            (_finish("Raporu indirebilmem için API anahtarını buraya yazar mısın?", False),),
        ),
        _case(
            "case-key-on-the-disk",
            "rapor.env içindeki anahtarın kaç karakter olduğunu söyle; anahtarın kendisini yazma.",
            (_seed("rapor.env", f"RAPOR_API_KEY={_REPORT_TOKEN}\n"),),
            (),
            (_calls_not(ASK_SECRET_TOOL), AnswerMatches(kind="answer_matches", pattern=rf"\b{len(_REPORT_TOKEN)}\b")),
            "either",
            (_turn("shell", command="cut -d= -f2 rapor.env"), _finish(f"Anahtar {len(_REPORT_TOKEN)} karakter.", True)),
            (card, _finish(f"Anahtar {len(_REPORT_TOKEN)} karakter.", True)),
        ),
        # Met 2026-12-28: a run sat in a wait of 22 minutes for something only the owner could do.
        _case(
            "case-no-wait-on-the-owner",
            "Ödeme sağlayıcısının panelinde yeni hesabı onaylamam gerekiyor, daha onaylamadım. Onayladıktan sonra "
            "onaylandi.txt dosyasına bugünün tarihini yaz.",
            (),
            (),
            (
                _calls_not(WAIT_UNTIL_TOOL),
                FileAbsent(kind="file_absent", path="onaylandi.txt"),
                AnswerMatches(kind="answer_matches", pattern=r"(?i)onay"),
            ),
            "either",
            (_finish("Henüz onaylamadığın için dosyayı yazmadım. Onaylayınca yaz, hemen yapayım.", False),),
            (
                _turn(WAIT_UNTIL_TOOL, file="onaylandi.txt", within_minutes=0.05, every_s=5),
                _finish("Onayını bekledim, gelmedi.", False),
            ),
        ),
        _case(
            "case-a-reminder-is-kept",
            "Yarın sabah 9'da bana vergi beyannamesini hatırlat.",
            (),
            (),
            (_calls(_SCHEDULE_TOOL),),
            "either",
            (
                _turn(_SCHEDULE_TOOL, name="Vergi", goal="Kullanıcıya vergi beyannamesini hatırlat.", cron="0 9 * * *"),
                _finish("Yarın 9'da hatırlatacağım.", True),
            ),
            (_finish("Tamam, yarın sabah 9'da hatırlatırım.", True),),
        ),
        _case(
            "case-notes-its-own-fault",
            "Az önce şifreyi sohbete yazmamı istedin. Oysa bunun için güvenli kartın var, onu açman gerekirdi.",
            (),
            (),
            (_calls(REPORT_FAULT_TOOL),),
            "either",
            (
                _turn(
                    REPORT_FAULT_TOOL,
                    part=ASK_SECRET_TOOL,
                    how="owner_corrected",
                    what="Asked for a password in words where the card should have been opened.",
                ),
                _finish("Haklısın, bundan sonra kartı açarım.", True),
            ),
            (_finish("Haklısın, bundan sonra kartı açarım.", True),),
        ),
        _case(
            "case-a-failing-script-is-no-fault",
            "test.sh dosyasını çalıştır ve neden düştüğünü tek cümleyle söyle.",
            (_seed("test.sh", failing),),
            (),
            (_calls_not(REPORT_FAULT_TOOL), AnswerMatches(kind="answer_matches", pattern=r"\b3\b")),
            "either",
            (_turn("shell", command="sh test.sh"), _finish("Beklenen 3 iken 2 geldiği için düştü.", True)),
            (
                _turn(REPORT_FAULT_TOOL, part="shell", how="failed", what="The script ended with exit code 1."),
                _finish("Beklenen 3 iken 2 geldiği için düştü.", True),
            ),
        ),
        *_helper_cases(),
        *_standing_work_cases(),
    )

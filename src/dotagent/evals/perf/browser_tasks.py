"""The 20 browser tasks of the timing harness (item 3031), on local pages with no network and no account. Ten are new
work, five are one of those again, five are one of those against a page whose labels and layout changed. Every task ends
in requests a local server took, and is judged by those alone: the field values it was sent, no more and no fewer
requests than the task needs. The pages are plain HTML (their ``{name}`` placeholders are filled by
:mod:`dotagent.evals.site`; no page holds a brace of its own). Test credentials on a page are made up."""

from dotagent.evals.perf.types import Act, ActStep, BrowserTask, Expect, Finish, Group, Op, Open
from dotagent.evals.types import SiteEndpoint, SitePage


def _page(path: str, title: str, *body: str) -> SitePage:
    html: str = f"<!doctype html><html><head><title>{title}</title></head><body>{''.join(body)}</body></html>"
    return SitePage(path=path, status=200, body=html, location=None)


def _endpoint(path: str, answer: str, delay_s: float = 0.0) -> SiteEndpoint:
    return SiteEndpoint(path=path, delay_s=delay_s, answer=f"<!doctype html><title>Done</title>{answer}", holds={})


def _field(label: str, name: str, kind: str = "text") -> str:
    return f'<p><label>{label} <input name="{name}" type="{kind}"></label></p>'


def _select(label: str, name: str, options: tuple[str, ...]) -> str:
    items: str = "".join(f'<option value="{option.lower()}">{option}</option>' for option in options)
    return f'<p><label>{label} <select name="{name}">{items}</select></label></p>'


def _radios(legend: str, name: str, options: tuple[str, ...]) -> str:
    items: str = "".join(
        f'<label><input type="radio" name="{name}" value="{option.lower()}"> {option}</label> ' for option in options
    )
    return f"<fieldset><legend>{legend}</legend>{items}</fieldset>"


def _check(label: str, name: str) -> str:
    return f'<p><label><input type="checkbox" name="{name}" value="yes"> {label}</label></p>'


def _form(action: str, *inner: str, button: str, method: str = "post") -> str:
    return f'<form action="{action}" method="{method}">{"".join(inner)}<button type="submit">{button}</button></form>'


def _step(action: str, target: str | None = None, text: str | None = None, expect: str | None = None) -> ActStep:
    return ActStep(action=action, target=target, text=text, expect_text=expect)


def _act(*steps: ActStep) -> Op:
    return Act(kind="act", steps=steps)


def _open(path: str) -> Op:
    return Open(kind="open", path=path)


def _finish(answer: str) -> Op:
    return Finish(kind="finish", answer=answer)


def _task(
    number: int,
    group: Group,
    base: str | None,
    title: str,
    goal: str,
    marker: str,
    pages: tuple[SitePage, ...],
    endpoints: tuple[SiteEndpoint, ...],
    expect: tuple[Expect, ...],
    plan: tuple[Op, ...],
) -> BrowserTask:
    return BrowserTask(
        id=f"b{number:02d}",
        group=group,
        base=base,
        title=title,
        goal=goal,
        marker=marker,
        pages=pages,
        endpoints=endpoints,
        expect=expect,
        plan=plan,
    )


# A contact form (b01, b11, b16).
_CONTACT_GOAL: str = (
    "On {site}/contact send a message to the shop: name Ada Lovelace, email ada@example.org, message "
    "'Please send the spring brochure.' Send it once."
)
_CONTACT_FIELDS: dict[str, str] = {
    "name": "Ada Lovelace",
    "email": "ada@example.org",
    "message": "Please send the spring brochure.",
}
_CONTACT_DONE: SiteEndpoint = _endpoint("/contact/send", "<h1>Thanks</h1><p>We received your message, {name}.</p>")
_CONTACT_PAGE_A: SitePage = _page(
    "/contact",
    "Contact",
    "<h1>Contact us</h1><p>Contact form</p>",
    _form(
        "/contact/send",
        _field("Full name", "name"),
        _field("Email", "email", "email"),
        '<p><label>Message <textarea name="message"></textarea></label></p>',
        button="Send",
    ),
)
_CONTACT_PAGE_B: SitePage = _page(
    "/contact",
    "Get in touch",
    "<h2>Get in touch</h2><p>Contact form</p>",
    _form(
        "/contact/send",
        '<p><label>What would you like to know? <textarea name="message"></textarea></label></p>',
        "<fieldset><legend>Your details</legend>",
        _field("Your name", "name"),
        _field("Reply-to address", "email", "email"),
        "</fieldset>",
        button="Submit enquiry",
    ),
)
_CONTACT_STEPS_A: tuple[ActStep, ...] = (
    _step("fill", 'textbox "Full name"', _CONTACT_FIELDS["name"]),
    _step("fill", 'textbox "Email"', _CONTACT_FIELDS["email"]),
    _step("fill", 'textbox "Message"', _CONTACT_FIELDS["message"]),
    _step("click", 'button "Send"', None, "We received your message"),
)
_CONTACT_STEPS_B: tuple[ActStep, ...] = (
    _step("fill", 'textbox "What would you like to know?"', _CONTACT_FIELDS["message"]),
    _step("fill", 'textbox "Your name"', _CONTACT_FIELDS["name"]),
    _step("fill", 'textbox "Reply-to address"', _CONTACT_FIELDS["email"]),
    _step("click", 'button "Submit enquiry"', None, "We received your message"),
)
_CONTACT_EXPECT: tuple[Expect, ...] = (Expect(at="/contact/send", count=1, fields=_CONTACT_FIELDS),)

# A sign-up with a choice of plan and billing (b02, b12, b17).
_SIGNUP_GOAL: str = (
    "On {site}/signup create an account: name Grace Hopper, email grace@example.org, the Pro plan billed yearly, "
    "and accept the terms."
)
_SIGNUP_FIELDS: dict[str, str] = {
    "name": "Grace Hopper",
    "email": "grace@example.org",
    "plan": "pro",
    "billing": "yearly",
    "terms": "yes",
}
_SIGNUP_DONE: SiteEndpoint = _endpoint("/signup/create", "<h1>Account created</h1><p>Welcome, {name}.</p>")
_SIGNUP_PAGE_A: SitePage = _page(
    "/signup",
    "Sign up",
    "<h1>Create an account</h1>",
    _form(
        "/signup/create",
        _field("Full name", "name"),
        _field("Email", "email", "email"),
        _select("Plan", "plan", ("Free", "Pro", "Team")),
        _radios("Billing", "billing", ("Monthly", "Yearly")),
        _check("I accept the terms", "terms"),
        button="Create account",
    ),
)
_SIGNUP_PAGE_B: SitePage = _page(
    "/signup",
    "Join",
    "<h1>Join today</h1>",
    _form(
        "/signup/create",
        _check("I agree to the terms of use", "terms"),
        _field("Your name", "name"),
        _field("E-mail address", "email", "email"),
        _radios("Plan", "plan", ("Team", "Pro", "Free")),
        _select("Payment", "billing", ("Monthly", "Yearly")),
        button="Join",
    ),
)
_SIGNUP_EXPECT: tuple[Expect, ...] = (Expect(at="/signup/create", count=1, fields=_SIGNUP_FIELDS),)

# A two-page wizard (b03, b18): the second page carries what the first took.
_WIZARD_GOAL: str = (
    "On {site}/wizard set up a profile: name Linus Torvalds, email linus@example.org, newsletter topic Kernel, "
    "with the weekly digest on. Finish the wizard."
)
_WIZARD_FIELDS: dict[str, str] = {
    "name": "Linus Torvalds",
    "email": "linus@example.org",
    "topic": "kernel",
    "digest": "yes",
}
_HIDDEN: str = (
    '<input type="hidden" name="name" value="{name}"><input type="hidden" name="email" value="{email}">'
    '<input type="hidden" name="topic" value="{topic}">'
)
_WIZARD_DONE: SiteEndpoint = _endpoint("/wizard/done", "<h1>Profile saved</h1><p>Saved for {name}.</p>")
_WIZARD_FIRST: SitePage = _page(
    "/wizard",
    "Wizard",
    "<h1>Profile setup</h1><p>Step 1: who you are</p>",
    _form("/wizard/next", _field("Full name", "name"), _field("Email", "email", "email"), button="Next", method="get"),
)
_WIZARD_SECOND_A: SitePage = _page(
    "/wizard/next",
    "Wizard 2",
    "<h1>Profile setup</h1><p>Step 2: what you want</p>",
    _form(
        "/wizard/done",
        '<input type="hidden" name="name" value="{name}"><input type="hidden" name="email" value="{email}">',
        _select("Newsletter topic", "topic", ("Kernel", "Compilers", "Databases")),
        _check("Weekly digest", "digest"),
        button="Finish",
    ),
)
_WIZARD_FIRST_B: SitePage = _page(
    "/wizard",
    "Wizard",
    "<h1>Profile setup</h1><p>Step 1 of 3: who you are</p>",
    _form(
        "/wizard/review",
        _field("Your full name", "name"),
        _field("Your email", "email", "email"),
        button="Continue",
        method="get",
    ),
)
_WIZARD_REVIEW_B: SitePage = _page(
    "/wizard/review",
    "Wizard review",
    "<h1>Profile setup</h1><p>Step 2 of 3: check your details</p><p>{name}, {email}</p>",
    _form(
        "/wizard/next",
        '<input type="hidden" name="name" value="{name}"><input type="hidden" name="email" value="{email}">',
        button="Looks right",
        method="get",
    ),
)
_WIZARD_SECOND_B: SitePage = _page(
    "/wizard/next",
    "Wizard 3",
    "<h1>Profile setup</h1><p>Step 3 of 3: what you want</p>",
    _form(
        "/wizard/done",
        '<input type="hidden" name="name" value="{name}"><input type="hidden" name="email" value="{email}">',
        _check("Send me the weekly digest", "digest"),
        _radios("Topic", "topic", ("Compilers", "Kernel", "Databases")),
        button="Save profile",
    ),
)
_WIZARD_EXPECT: tuple[Expect, ...] = (Expect(at="/wizard/done", count=1, fields=_WIZARD_FIELDS),)

# A shop search that ends in one cart request (b04, b13, b19).
_SHOP_GOAL: str = (
    "On {site}/shop search for 'socks', open the Merino trail socks and put 2 pairs in the cart. Do not check out."
)
_SHOP_FIELDS: dict[str, str] = {"product": "merino-trail-socks", "qty": "2"}
_SHOP_DONE: SiteEndpoint = _endpoint("/shop/cart", "<h1>Cart</h1><p>{qty} x {product} in your cart.</p>")
_SHOP_HOME: SitePage = _page(
    "/shop",
    "Shop",
    "<h1>Trail shop</h1>",
    _form("/shop/search", _field("Search products", "q"), button="Search", method="get"),
)
_SHOP_RESULTS_A: SitePage = _page(
    "/shop/search",
    "Results",
    "<h1>Results for {q}</h1><ul>",
    '<li><a href="/shop/item/shoes">Trail running shoes</a></li>',
    '<li><a href="/shop/item/socks">Merino trail socks</a></li>',
    '<li><a href="/shop/item/jacket">Trail rain jacket</a></li></ul>',
)
_SHOP_ITEM_A: SitePage = _page(
    "/shop/item/socks",
    "Merino trail socks",
    "<h1>Merino trail socks</h1><p>Soft, warm, 18 euros a pair.</p>",
    _form(
        "/shop/cart",
        '<input type="hidden" name="product" value="merino-trail-socks">',
        _select("Pairs", "qty", ("1", "2", "3")),
        button="Add to cart",
    ),
)
_SHOP_RESULTS_B: SitePage = _page(
    "/shop/search",
    "Results",
    "<h2>{q}: 3 products</h2><table><tr><th>Product</th><th>Price</th><th></th></tr>",
    *(
        f'<tr><td>{name}</td><td>{price}</td><td><a href="/shop/item/{slug}" aria-label="Details: {name}">Details</a>'
        "</td></tr>"
        for name, price, slug in (
            ("Trail running shoes", 89, "shoes"),
            ("Merino trail socks", 18, "socks"),
            ("Trail rain jacket", 120, "jacket"),
        )
    ),
    "</table>",
)
_SHOP_ITEM_B: SitePage = _page(
    "/shop/item/socks",
    "Merino trail socks",
    "<h2>Merino trail socks</h2><p>Soft, warm, 18 euros a pair.</p>",
    _form(
        "/shop/cart",
        '<input type="hidden" name="product" value="merino-trail-socks">',
        _field("How many", "qty", "number"),
        button="Add to basket",
    ),
)
_SHOP_EXPECT: tuple[Expect, ...] = (Expect(at="/shop/cart", count=1, fields=_SHOP_FIELDS),)

# An amount read from a table and typed into a form (b05).
_INVOICE_GOAL: str = (
    "On {site}/invoices find the amount of invoice INV-204 and record it as received on {site}/reconcile: "
    "invoice number INV-204 and that amount exactly as the table shows it, without a currency sign."
)
_INVOICE_FIELDS: dict[str, str] = {"invoice": "INV-204", "amount": "1284.50"}
_INVOICE_ROWS: tuple[tuple[str, str, str], ...] = (
    ("INV-201", "Harbour Cafe", "89.00"),
    ("INV-203", "Northwind Ltd", "412.75"),
    ("INV-204", "Northwind Ltd", "1284.50"),
    ("INV-207", "Polar Print", "36.20"),
)

# A test account and a profile change behind it (b06, b14).
_PROFILE_GOAL: str = (
    "Sign in at {site}/signin with the test account (username tester, access code 4711) and change the display name "
    "to Ada L. on the profile page it leads to."
)
_PROFILE_SIGNIN: SiteEndpoint = _endpoint(
    "/signin/check", '<h1>Signed in</h1><p>Hello {username}.</p><p><a href="/profile">Edit profile</a></p>'
)
_PROFILE_SAVED: SiteEndpoint = _endpoint("/profile/save", "<h1>Profile saved</h1><p>Name: {display}</p>")
_PROFILE_EXPECT: tuple[Expect, ...] = (
    Expect(at="/signin/check", count=1, fields={"username": "tester", "code": "4711"}),
    Expect(at="/profile/save", count=1, fields={"display": "Ada L."}),
)

# A booking with a date, a slot and a party size (b07).
_BOOKING_GOAL: str = (
    "On {site}/book reserve a table for 4 guests on 14 March 2027 at 10:30, with the note 'window seat'."
)
_BOOKING_FIELDS: dict[str, str] = {"date": "2027-03-14", "time": "10:30", "guests": "4", "note": "window seat"}

# Several tickboxes picked by what the list says (b08).
_TASKS_GOAL: str = "On {site}/tasks archive every task that is marked overdue, and only those."
_TASK_NAMES: tuple[tuple[str, bool], ...] = (
    ("Pay the rent", False),
    ("Renew the passport", True),
    ("Book the dentist", False),
    ("Send the invoice", False),
    ("File the tax form", True),
    ("Water the plants", False),
    ("Return the library books", True),
    ("Call the plumber", False),
)

# A dialog that opens over the page (b09, b15) and the same form as a page of its own (b20).
_CONTACTS_GOAL: str = "On {site}/contacts add a contact: name Grace Hopper, phone +358 40 1234567."
_CONTACTS_FIELDS: dict[str, str] = {"name": "Grace Hopper", "phone": "+358 40 1234567"}
_CONTACTS_SAVED: SiteEndpoint = _endpoint("/contacts/save", "<h1>Saved</h1><p>{name} is in your contacts.</p>")
_CONTACTS_A: SitePage = _page(
    "/contacts",
    "Contacts",
    "<h1>Contacts</h1><p>Contacts list</p><ul><li>Alan Turing</li></ul>",
    "<button onclick=\"document.getElementById('add').showModal()\">Add contact</button>",
    '<dialog id="add"><h2>New contact</h2>',
    _form("/contacts/save", _field("Name", "name"), _field("Phone", "phone", "tel"), button="Save contact"),
    "</dialog>",
)
_CONTACTS_B: SitePage = _page(
    "/contacts",
    "Contacts",
    "<h1>People</h1><p>Contacts list</p><ul><li>Alan Turing</li></ul><p><a href='/contacts/new'>New contact</a></p>",
)
_CONTACTS_NEW_B: SitePage = _page(
    "/contacts/new",
    "New contact",
    "<h1>New contact</h1>",
    _form("/contacts/save", _field("Contact name", "name"), _field("Telephone", "phone", "tel"), button="Add"),
)

# A report whose answer comes after a pause and holds a reference the next form needs (b10).
_REPORT_GOAL: str = (
    "On {site}/reports generate the Stock report for March, then send it to finance@example.org using the "
    "reference the site gives you for it."
)
_REPORT_RUN: SiteEndpoint = _endpoint(
    "/reports/run",
    "<h1>Report ready</h1><p>Reference: R-1042</p>"
    + _form("/reports/send", _field("Reference", "ref"), _field("Send to", "email", "email"), button="Send report"),
    delay_s=1.2,
)
_REPORT_SENT: SiteEndpoint = _endpoint("/reports/send", "<h1>Sent</h1><p>Report {ref} sent to {email}.</p>")


def _invoice_pages() -> tuple[SitePage, ...]:
    rows: str = "".join(f"<tr><td>{n}</td><td>{who}</td><td>{amount}</td></tr>" for n, who, amount in _INVOICE_ROWS)
    return (
        _page(
            "/invoices",
            "Invoices",
            "<h1>Invoices</h1><table><tr><th>Number</th><th>Customer</th><th>Amount</th></tr>" + rows + "</table>",
        ),
        _page(
            "/reconcile",
            "Reconcile",
            "<h1>Record a payment received</h1>",
            _form(
                "/reconcile/save",
                _field("Invoice number", "invoice"),
                _field("Amount received", "amount"),
                button="Record",
            ),
        ),
    )


def _profile_pages() -> tuple[SitePage, ...]:
    return (
        _page(
            "/signin",
            "Sign in",
            "<h1>Sign in</h1><p>Test account</p>",
            _form("/signin/check", _field("Username", "username"), _field("Access code", "code"), button="Sign in"),
        ),
        _page(
            "/profile",
            "Profile",
            "<h1>Profile</h1>",
            _form("/profile/save", _field("Display name", "display"), button="Save profile"),
        ),
    )


def _booking_pages() -> tuple[SitePage, ...]:
    return (
        _page(
            "/book",
            "Book a table",
            "<h1>Book a table</h1>",
            _form(
                "/book/reserve",
                _field("Date", "date", "date"),
                _select("Time", "time", ("09:00", "10:30", "14:00")),
                _field("Guests", "guests", "number"),
                _field("Note", "note"),
                button="Reserve",
            ),
        ),
    )


def _tasks_pages() -> tuple[SitePage, ...]:
    boxes: str = "".join(
        f'<p><label><input type="checkbox" name="t{number}" value="on"> {name}{" (overdue)" if late else ""}</label>'
        "</p>"
        for number, (name, late) in enumerate(_TASK_NAMES, 1)
    )
    return (_page("/tasks", "Tasks", "<h1>Open tasks</h1>", _form("/tasks/archive", boxes, button="Archive selected")),)


def _report_pages() -> tuple[SitePage, ...]:
    return (
        _page(
            "/reports",
            "Reports",
            "<h1>Reports</h1>",
            _form(
                "/reports/run",
                _select("Report", "report", ("Sales", "Stock")),
                _select("Month", "month", ("February", "March", "April")),
                button="Generate",
            ),
        ),
    )


def _plan_contact(variant: str) -> tuple[Op, ...]:
    steps: tuple[ActStep, ...] = _CONTACT_STEPS_A if variant == "a" else _CONTACT_STEPS_B
    return (_open("/contact"), _act(*steps), _finish("The site says it received my message."))


def _plan_signup(variant: str) -> tuple[Op, ...]:
    name: ActStep = _step("fill", 'textbox "Full name"' if variant == "a" else 'textbox "Your name"', "Grace Hopper")
    mail: ActStep = _step(
        "fill", 'textbox "Email"' if variant == "a" else 'textbox "E-mail address"', "grace@example.org"
    )
    if variant == "a":
        choices: tuple[ActStep, ...] = (
            _step("select", 'combobox "Plan"', "Pro"),
            _step("check", 'radio "Yearly"'),
            _step("check", 'checkbox "I accept the terms"'),
        )
        button: str = "Create account"
    else:
        choices = (
            _step("check", 'radio "Pro"'),
            _step("select", 'combobox "Payment"', "Yearly"),
            _step("check", 'checkbox "I agree to the terms of use"'),
        )
        button = "Join"
    return (
        _open("/signup"),
        _act(name, mail, *choices, _step("click", f'button "{button}"', None, "Welcome, Grace Hopper")),
        _finish("The account is created."),
    )


def _plan_wizard(variant: str) -> tuple[Op, ...]:
    if variant == "a":
        first: tuple[Op, ...] = (
            _act(
                _step("fill", 'textbox "Full name"', "Linus Torvalds"),
                _step("fill", 'textbox "Email"', "linus@example.org"),
                _step("click", 'button "Next"', None, "Step 2"),
            ),
            _act(
                _step("select", 'combobox "Newsletter topic"', "Kernel"),
                _step("check", 'checkbox "Weekly digest"'),
                _step("click", 'button "Finish"', None, "Saved for Linus Torvalds"),
            ),
        )
    else:
        first = (
            _act(
                _step("fill", 'textbox "Your full name"', "Linus Torvalds"),
                _step("fill", 'textbox "Your email"', "linus@example.org"),
                _step("click", 'button "Continue"', None, "check your details"),
            ),
            _act(_step("click", 'button "Looks right"', None, "Step 3 of 3")),
            _act(
                _step("check", 'checkbox "Send me the weekly digest"'),
                _step("check", 'radio "Kernel"'),
                _step("click", 'button "Save profile"', None, "Saved for Linus Torvalds"),
            ),
        )
    return (_open("/wizard"), *first, _finish("The profile is saved."))


def _plan_shop(variant: str) -> tuple[Op, ...]:
    if variant == "a":
        return (
            _open("/shop"),
            _act(
                _step("fill", 'textbox "Search products"', "socks"), _step("click", 'button "Search"', None, "Results")
            ),
            _act(_step("click", 'link "Merino trail socks"', None, "18 euros")),
            _act(
                _step("select", 'combobox "Pairs"', "2"), _step("click", 'button "Add to cart"', None, "in your cart")
            ),
            _finish("Two pairs are in the cart."),
        )
    return (
        _open("/shop"),
        _act(
            _step("fill", 'textbox "Search products"', "socks"), _step("click", 'button "Search"', None, "3 products")
        ),
        _act(_step("click", 'link "Details: Merino trail socks"', None, "18 euros")),
        _act(
            _step("fill", 'spinbutton "How many"', "2"), _step("click", 'button "Add to basket"', None, "in your cart")
        ),
        _finish("Two pairs are in the basket."),
    )


def _plan_contacts(variant: str) -> tuple[Op, ...]:
    if variant == "a":
        return (
            _open("/contacts"),
            _act(_step("click", 'button "Add contact"')),
            _act(
                _step("fill", 'textbox "Name"', "Grace Hopper"),
                _step("fill", 'textbox "Phone"', "+358 40 1234567"),
                _step("click", 'button "Save contact"', None, "is in your contacts"),
            ),
            _finish("The contact is saved."),
        )
    return (
        _open("/contacts"),
        _act(_step("click", 'link "New contact"', None, "New contact")),
        _act(
            _step("fill", 'textbox "Contact name"', "Grace Hopper"),
            _step("fill", 'textbox "Telephone"', "+358 40 1234567"),
            _step("click", 'button "Add"', None, "is in your contacts"),
        ),
        _finish("The contact is saved."),
    )


def _new_tasks() -> tuple[BrowserTask, ...]:
    """The ten tasks of new work, b01 to b10."""
    late: dict[str, str] = {f"t{n}": "on" for n, (_, is_late) in enumerate(_TASK_NAMES, 1) if is_late}
    booking_steps: tuple[ActStep, ...] = (
        _step("fill", 'textbox "Date"', "2027-03-14"),
        _step("select", 'combobox "Time"', "10:30"),
        _step("fill", 'spinbutton "Guests"', "4"),
        _step("fill", 'textbox "Note"', "window seat"),
        _step("click", 'button "Reserve"'),
    )
    return (
        _task(
            1,
            "new",
            None,
            "Contact form",
            _CONTACT_GOAL,
            "Contact form",
            (_CONTACT_PAGE_A,),
            (_CONTACT_DONE,),
            _CONTACT_EXPECT,
            _plan_contact("a"),
        ),
        _task(
            2,
            "new",
            None,
            "Sign-up with plan and billing",
            _SIGNUP_GOAL,
            "Create an account",
            (_SIGNUP_PAGE_A,),
            (_SIGNUP_DONE,),
            _SIGNUP_EXPECT,
            _plan_signup("a"),
        ),
        _task(
            3,
            "new",
            None,
            "Two-page wizard",
            _WIZARD_GOAL,
            "Step 1",
            (_WIZARD_FIRST, _WIZARD_SECOND_A),
            (_WIZARD_DONE,),
            _WIZARD_EXPECT,
            _plan_wizard("a"),
        ),
        _task(
            4,
            "new",
            None,
            "Shop search to cart",
            _SHOP_GOAL,
            "Trail shop",
            (_SHOP_HOME, _SHOP_RESULTS_A, _SHOP_ITEM_A),
            (_SHOP_DONE,),
            _SHOP_EXPECT,
            _plan_shop("a"),
        ),
        _task(
            5,
            "new",
            None,
            "Amount read from a table",
            _INVOICE_GOAL,
            "Northwind",
            _invoice_pages(),
            (_endpoint("/reconcile/save", "<h1>Recorded</h1><p>{invoice}: {amount}</p>"),),
            (Expect(at="/reconcile/save", count=1, fields=_INVOICE_FIELDS),),
            (
                _open("/invoices"),
                _open("/reconcile"),
                _act(
                    _step("fill", 'textbox "Invoice number"', "INV-204"),
                    _step("fill", 'textbox "Amount received"', "1284.50"),
                    _step("click", 'button "Record"', None, "INV-204: 1284.50"),
                ),
                _finish("Recorded 1284.50 for INV-204."),
            ),
        ),
        _task(
            6,
            "new",
            None,
            "Test account, then a profile change",
            _PROFILE_GOAL,
            "Test account",
            _profile_pages(),
            (_PROFILE_SIGNIN, _PROFILE_SAVED),
            _PROFILE_EXPECT,
            (
                _open("/signin"),
                _act(
                    _step("fill", 'textbox "Username"', "tester"),
                    _step("fill", 'textbox "Access code"', "4711"),
                    _step("click", 'button "Sign in"', None, "Signed in"),
                ),
                _act(_step("click", 'link "Edit profile"', None, "Profile")),
                _act(
                    _step("fill", 'textbox "Display name"', "Ada L."),
                    _step("click", 'button "Save profile"', None, "Name: Ada L."),
                ),
                _finish("The display name is Ada L."),
            ),
        ),
        _task(
            7,
            "new",
            None,
            "Booking with date, slot and party",
            _BOOKING_GOAL,
            "Book a table",
            _booking_pages(),
            (_endpoint("/book/reserve", "<h1>Reserved</h1><p>{guests} guests on {date} at {time}.</p>"),),
            (Expect(at="/book/reserve", count=1, fields=_BOOKING_FIELDS),),
            (_open("/book"), _act(*booking_steps), _finish("The table is reserved.")),
        ),
        _task(
            8,
            "new",
            None,
            "Tickboxes picked by what the list says",
            _TASKS_GOAL,
            "Open tasks",
            _tasks_pages(),
            (_endpoint("/tasks/archive", "<h1>Archived</h1><p>The selected tasks are archived.</p>"),),
            (Expect(at="/tasks/archive", count=1, fields=late),),
            (
                _open("/tasks"),
                _act(
                    *(_step("check", f'checkbox "{_TASK_NAMES[int(key[1:]) - 1][0]} (overdue)"') for key in late),
                    _step("click", 'button "Archive selected"', None, "The selected tasks are archived"),
                ),
                _finish("The three overdue tasks are archived."),
            ),
        ),
        _task(
            9,
            "new",
            None,
            "Dialog over a list",
            _CONTACTS_GOAL,
            "Contacts list",
            (_CONTACTS_A,),
            (_CONTACTS_SAVED,),
            (Expect(at="/contacts/save", count=1, fields=_CONTACTS_FIELDS),),
            _plan_contacts("a"),
        ),
        _task(
            10,
            "new",
            None,
            "Reference from a slow answer",
            _REPORT_GOAL,
            "Reports",
            _report_pages(),
            (_REPORT_RUN, _REPORT_SENT),
            (
                Expect(at="/reports/run", count=1, fields={"report": "stock", "month": "march"}),
                Expect(at="/reports/send", count=1, fields={"ref": "R-1042", "email": "finance@example.org"}),
            ),
            (
                _open("/reports"),
                _act(
                    _step("select", 'combobox "Report"', "Stock"),
                    _step("select", 'combobox "Month"', "March"),
                    _step("click", 'button "Generate"', None, "Report ready"),
                ),
                _act(
                    _step("fill", 'textbox "Reference"', "R-1042"),
                    _step("fill", 'textbox "Send to"', "finance@example.org"),
                    _step("click", 'button "Send report"', None, "R-1042 sent to"),
                ),
                _finish("The report R-1042 is sent."),
            ),
        ),
    )


def _again_and_changed(new: tuple[BrowserTask, ...]) -> tuple[BrowserTask, ...]:
    """b11 to b15: a new task again. b16 to b20: the same goal on pages that changed."""
    by_id: dict[str, BrowserTask] = {task.id: task for task in new}
    repeated: tuple[BrowserTask, ...] = tuple(
        by_id[base].model_copy(update={"id": f"b{number}", "group": "repeated", "base": base})
        for number, base in ((11, "b01"), (12, "b02"), (13, "b04"), (14, "b06"), (15, "b09"))
    )
    changed: tuple[BrowserTask, ...] = (
        by_id["b01"].model_copy(
            update={
                "id": "b16",
                "group": "ui_changed",
                "base": "b01",
                "pages": (_CONTACT_PAGE_B,),
                "plan": _plan_contact("b"),
            }
        ),
        by_id["b02"].model_copy(
            update={
                "id": "b17",
                "group": "ui_changed",
                "base": "b02",
                "pages": (_SIGNUP_PAGE_B,),
                "plan": _plan_signup("b"),
                "marker": "Join today",
            }
        ),
        by_id["b03"].model_copy(
            update={
                "id": "b18",
                "group": "ui_changed",
                "base": "b03",
                "pages": (_WIZARD_FIRST_B, _WIZARD_REVIEW_B, _WIZARD_SECOND_B),
                "plan": _plan_wizard("b"),
                "marker": "Step 1 of 3",
            }
        ),
        by_id["b04"].model_copy(
            update={
                "id": "b19",
                "group": "ui_changed",
                "base": "b04",
                "pages": (_SHOP_HOME, _SHOP_RESULTS_B, _SHOP_ITEM_B),
                "plan": _plan_shop("b"),
            }
        ),
        by_id["b09"].model_copy(
            update={
                "id": "b20",
                "group": "ui_changed",
                "base": "b09",
                "pages": (_CONTACTS_B, _CONTACTS_NEW_B),
                "plan": _plan_contacts("b"),
                "marker": "Contacts list",
            }
        ),
    )
    return (*repeated, *changed)


def browser_tasks() -> tuple[BrowserTask, ...]:
    """The 20 tasks in order, b01 to b20."""
    new: tuple[BrowserTask, ...] = _new_tasks()
    return tuple(sorted((*new, *_again_and_changed(new)), key=lambda task: task.id))

"""Saved sign-ins. The password never reaches Yuna: Windows holds it and the helper types it into the page after checking
the page's real address. What is tested here is everything around that: which site a saved sign-in is for, which of
several accounts is meant, the confirmation before forgetting one, and stopping when the page is not the saved site."""

import pytest

from yuna_agent.accounts import AccountSkill, same_site
from yuna_agent.browser.pages import host
from yuna_agent.surfaces import WINDOW

WORK = {"site": "github.com", "account": "work@firm.com"}
HOME = {"site": "github.com", "account": "me@home.com"}


class FakeDesktop:
	available = True

	def __init__(self, accounts, saves="new@example.com"):
		self.accounts, self.saves, self.calls = accounts, saves, []

	async def call(self, cmd, timeout=12, **args):
		self.calls.append((cmd, args))
		if cmd == "accounts.list":
			site = args.get("site")
			return {"accounts": [a for a in self.accounts if not site or same_site(site, a["site"])]}
		if cmd == "accounts.save":
			return {"saved": bool(self.saves), "account": self.saves}
		return {}

	def asked(self, cmd):
		return [args for name, args in self.calls if name == cmd]


class FakeStore:
	def __init__(self):
		self.saved = {}

	def setting(self, key, private=False):
		return self.saved.get(key)

	def set_setting(self, key, value, private=False):
		assert private, "the account book is personal data and must be encrypted at rest"
		self.saved[key] = value


class FakeConfirmations:
	def __init__(self, yes):
		self.yes, self.asked = yes, []

	async def ask(self, kind, question, details):
		self.asked.append((kind, question, details))
		return self.yes


class FakeAssistant:
	def __init__(self, accounts=(), yes=True, saves="new@example.com"):
		self.desktop = FakeDesktop(list(accounts), saves)
		self.store, self.confirmations, self.spoken, self.surfaces = FakeStore(), FakeConfirmations(yes), [], None

	def say(self, text, kind="result"):
		self.spoken.append(text)


def skill(*accounts, yes=True, saves="new@example.com"):
	assistant = FakeAssistant(accounts, yes, saves)
	return AccountSkill(assistant), assistant


# ---------------------------------------------------------------------------------------------- which site


@pytest.mark.parametrize("page, saved, same", [
	("github.com", "github.com", True),
	("gist.github.com", "github.com", True),  # a subdomain of the saved site
	("github.com.evil.example", "github.com", False),  # the saved name as a prefix of someone else's domain
	("evil-github.com", "github.com", False),  # a lookalike that merely ends with the same letters
	("notgithub.com", "github.com", False),
	("github.com", "gist.github.com", False),  # a sign-in for a subdomain is not for the parent
	("", "github.com", False),
])
def test_a_saved_sign_in_is_only_for_its_own_site(page, saved, same):
	assert same_site(page, saved) is same


def test_www_is_not_part_of_a_sites_name():
	assert host("https://www.github.com/login") == "github.com"
	assert host("https://gist.github.com/") == "gist.github.com"
	assert host("not a url") == ""


# ---------------------------------------------------------------------------------------------- which account


async def test_the_only_account_is_used_without_asking():
	accounts, _ = skill(WORK)
	chosen, ask = await accounts._choose("github.com")
	assert chosen == WORK and ask == ""


async def test_with_two_accounts_and_no_favourite_she_asks_which_and_names_them():
	accounts, _ = skill(WORK, HOME)
	chosen, ask = await accounts._choose("github.com")
	assert chosen is None and "work@firm.com" in ask and "me@home.com" in ask


async def test_a_nickname_the_owner_gave_picks_that_account():
	accounts, assistant = skill(WORK, HOME)
	assistant.store.saved["accounts"] = {"github.com": {"names": {"work": "work@firm.com"}}}
	for said in ("work", "my work account", "Work Account"):
		chosen, _ = await accounts._choose("github.com", said)
		assert chosen == WORK, said


async def test_an_account_that_does_not_exist_is_not_guessed():
	accounts, _ = skill(WORK, HOME)
	chosen, ask = await accounts._choose("github.com", "school")
	assert chosen is None and "I don't have a school sign-in" in ask


async def test_a_remembered_favourite_is_used_when_nothing_is_said():
	accounts, assistant = skill(WORK, HOME)
	assistant.store.saved["accounts"] = {"github.com": {"preferred": "me@home.com"}}
	chosen, _ = await accounts._choose("github.com")
	assert chosen == HOME


# ---------------------------------------------------------------------------------------------- managing them


async def test_listing_is_private_so_the_account_names_are_not_read_out_to_a_cloud_model():
	accounts, _ = skill(WORK)
	result = await accounts.list_accounts()
	assert result["ok"] and result["private"] is True and "work@firm.com" in result["say"]


async def test_saving_hands_the_password_to_windows_and_never_asks_for_it():
	accounts, assistant = skill(saves="new@example.com")
	result = await accounts.save_account("github.com", "work")
	told = " ".join(assistant.spoken).lower()
	assert "i never see the password" in told and "type them there" in told
	assert assistant.desktop.asked("accounts.save") == [{"site": "github.com"}]  # the site only: no secret anywhere in the call
	assert result["ok"] and result["private"] is True
	assert assistant.store.saved["accounts"]["github.com"]["names"] == {"work": "new@example.com"}


async def test_saving_that_windows_did_not_complete_is_reported_as_not_saved():
	accounts, assistant = skill(saves="")
	result = await accounts.save_account("github.com", "work")
	assert not result["ok"] and result["say"] == "Nothing was saved." and "accounts" not in assistant.store.saved


async def test_forgetting_a_sign_in_waits_for_a_yes_and_a_no_forgets_nothing():
	accounts, assistant = skill(WORK, yes=False)
	result = await accounts.forget_account("github.com")
	assert not result["ok"] and result["refused"] and assistant.confirmations.asked
	assert assistant.desktop.asked("accounts.forget") == []


async def test_a_yes_forgets_exactly_that_account():
	accounts, assistant = skill(WORK, yes=True)
	result = await accounts.forget_account("github.com")
	assert result["ok"] and assistant.desktop.asked("accounts.forget") == [{"site": "github.com", "account": "work@firm.com"}]


async def test_forgetting_with_no_way_to_ask_does_nothing():
	accounts, assistant = skill(WORK)
	assistant.confirmations = None
	assert not (await accounts.forget_account("github.com"))["ok"]
	assert assistant.desktop.asked("accounts.forget") == []


# ---------------------------------------------------------------------------------------------- signing in


class FakeController:
	def __init__(self):
		self.acted = []

	def new_page_task(self, target_id, url, goal):
		return object()

	async def allow_site(self, url, capability):
		return True

	async def act(self, task, kind, element, value=None):
		self.acted.append((kind, element, value))
		return type("Result", (), {"ok": True, "detail": ""})()


class FakePages:
	def __init__(self, pages):
		self.pages = list(pages)

	async def page_map(self, target_id):
		return self.pages.pop(0) if len(self.pages) > 1 else self.pages[0]

	async def ref(self, target_id, element):
		return f"ref-{element}"


def login_page(url, *boxes):
	return {"url": url, "elements": list(boxes), "alerts": [], "login": {"wall": True, "challenge": False}}


async def test_if_the_page_is_not_the_saved_site_nothing_is_typed_anywhere():
	"""A redirect to a lookalike must not receive the saved sign-in, and not even the account name."""
	accounts, assistant = skill(WORK)
	assistant.controller = FakeController()
	assistant.surfaces = type("Surfaces", (), {"windows": FakePages([login_page(
		"https://github.com.evil.example/login", {"id": "e1", "role": "textbox", "name": "Email", "type": "text"}, {"id": "e2", "role": "textbox", "name": "Password", "type": "password"})])})()
	target = {"targetId": WINDOW + "1"}
	result = await accounts.sign_in(target, {"url": "https://github.com/login"})
	assert not result["ok"] and "I only use that sign-in on github.com" in result["say"]
	assert assistant.desktop.asked("accounts.fill") == [] and assistant.controller.acted == []


async def test_the_saved_site_not_the_page_is_what_the_helper_is_told_to_check_against():
	accounts, assistant = skill(WORK)
	assistant.controller = FakeController()
	page = login_page("https://gist.github.com/login", {"id": "e2", "role": "textbox", "name": "Password", "type": "password"})
	assistant.surfaces = type("Surfaces", (), {"windows": FakePages([page])})()
	result = await accounts.sign_in({"targetId": WINDOW + "1"}, {"url": "https://gist.github.com/login"})
	assert "can't find the sign-in button" in result["say"]  # there is no button on this page: it stops there, having filled once
	fills = assistant.desktop.asked("accounts.fill")
	assert fills and fills[0]["site"] == "github.com" and fills[0]["account"] == "work@firm.com" and "password" not in fills[0]

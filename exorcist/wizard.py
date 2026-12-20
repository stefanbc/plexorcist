"""The interactive setup wizard (plexorcist.py --config)

It walks through choosing a media server, connecting to it (the connection is
tested, and the server's users and libraries are offered as choices), the
safety settings and notifications, then shows a summary before saving.
Nothing is written until the user confirms, and Ctrl+C leaves the file as it was.
"""

import getpass
from dataclasses import replace

from exorcist import EXIT_CONFIG, EXIT_OK, ConfigError, ConfigNotFoundError
from exorcist.config import (
    default_config,
    find_config,
    is_set,
    parse_older_than,
    read_config,
    validate_url,
    validate_webhook,
    write_config,
    yaml_path_for,
)
from exorcist.http_client import HttpClient
from exorcist.log import LOGGER, REDACTOR
from exorcist.providers import PROVIDERS, create_provider, library_reference, match_library

WELCOME = """
    Behold! Thou art about to bind Plexorcist unto thy media server.
    Answer but a few questions, and thy disk shall be freed of what was seen.

    Press Enter to keep the value in [brackets]. Ctrl+C stops without saving.
"""
FAREWELL = """
    I thanketh thee, forsooth! Thy configuration is written,
    and may it bring forth great fruit in thine endeavours.
"""
INTERRUPTED = "\n\nThou hast interrupted the configuration of Plexorcist! Nothing was saved."
STEPS = 5
CLEAR = "-"  # Typed to clear an optional secret


class Prompter:
    """Asks questions on the terminal; tests pass their own read and write functions"""

    def __init__(self, read=input, read_secret=getpass.getpass, write=print):
        self.read = read
        self.read_secret = read_secret
        self.write = write

    def say(self, text=""):
        """Print a line"""

        self.write(text)

    def step(self, number, title):
        """Print a step heading"""

        self.say(f"\n  Step {number} of {STEPS}: {title}\n  {'─' * (len(title) + 13)}")

    def ask(self, question, default="", check=None):
        """Ask until the answer passes check (which returns an error message or None)"""

        hint = f" [{default}]" if default else ""
        while True:
            answer = self.read(f"  {question}{hint}: ").strip() or default
            error = check(answer) if check else None
            if not error:
                return answer
            self.say(f"  ✖ {error}")

    def ask_secret(self, question, current, required=False, check=None):
        """Ask for a secret without echoing it

        Enter keeps the current value; when optional, '-' clears it.
        """

        if is_set(current):
            hint = " (Enter keeps the current one" + (", - removes it)" if not required else ")")
        else:
            hint = "" if required else " (Enter skips)"
        while True:
            answer = self.read_secret(f"  {question}{hint}: ").strip()
            if not answer:
                if is_set(current) or not required:
                    return current if is_set(current) else ""
                self.say("  ✖ This is required.")
                continue
            if answer == CLEAR and not required:
                return ""
            error = check(answer) if check else None
            if not error:
                return answer
            self.say(f"  ✖ {error}")

    def confirm(self, question, default=True):
        """Ask a yes/no question"""

        hint = "Y/n" if default else "y/N"
        while True:
            answer = self.read(f"  {question} [{hint}]: ").strip().lower()
            if not answer:
                return default
            if answer in ("y", "yes", "n", "no"):
                return answer.startswith("y")
            self.say("  ✖ Please answer y or n.")

    def choose(self, question, options, default=0):
        """Pick one option; returns its index"""

        self.say(f"  {question}")
        for number, option in enumerate(options, 1):
            self.say(f"    {number}) {option}")
        answer = self.ask("Number", str(default + 1), check=_number_check(len(options)))
        return int(answer) - 1

    def choose_many(self, question, options, defaults):
        """Pick one or more options; returns their indexes"""

        self.say(f"  {question}")
        for number, option in enumerate(options, 1):
            self.say(f"    {number}) {option}")
        default = ", ".join(str(index + 1) for index in defaults)
        answer = self.ask(
            "Numbers, separated by commas", default, check=_numbers_check(len(options))
        )
        return sorted({int(part) - 1 for part in answer.replace(" ", "").split(",")})

    def ask_lines(self, question):
        """Ask for entries one per line, until an empty line"""

        self.say(f"  {question} One per line; an empty line finishes.")
        lines = []
        while True:
            line = self.read("    > ").strip()
            if not line:
                return lines
            lines.append(line)


def plural(count, noun):
    """'1 library', '3 libraries'"""

    if count == 1:
        return f"1 {noun}"
    return f"{count} {noun[:-1] + 'ies' if noun.endswith('y') else noun + 's'}"


def _number_check(count):
    def check(answer):
        if answer.isdigit() and 1 <= int(answer) <= count:
            return None
        return f"Enter a number from 1 to {count}."

    return check


def _numbers_check(count):
    single = _number_check(count)

    def check(answer):
        parts = answer.replace(" ", "").split(",")
        if not answer or any(single(part) for part in parts):
            return f"Enter one or more numbers from 1 to {count}, such as 1, 3."
        return None

    return check


def _config_error_check(validate):
    """Turn a validator that raises ConfigError into a check that returns its message"""

    def check(answer):
        try:
            validate(answer)
        except ConfigError as err:
            return str(err)
        return None

    return check


# ────────────────────────────── Steps ──────────────────────────────


def ask_provider(prompter, config):
    """Step 1: which media server"""

    prompter.step(1, "Media server")
    names = list(PROVIDERS)
    index = prompter.choose(
        "Which media server do you use?",
        [PROVIDERS[name].label for name in names],
        names.index(config.provider),
    )
    return names[index]


def ask_server(prompter, config, name, http):
    """Step 2: address and sign-in, tested against the server

    Returns:
        tuple[ServerConfig, list[Library] | None]: The settings, and the server's
        libraries (None if the connection was not confirmed)
    """

    provider_class = PROVIDERS[name]
    server = config.servers[name]
    prompter.step(2, f"Connect to {provider_class.label}")
    while True:
        url = prompter.ask(
            f"{provider_class.label} server address",
            server.url,
            check=_config_error_check(lambda value: validate_url(value, "It")),
        )
        url = validate_url(url, "It")
        prompter.say(f"  Find your {provider_class.token_label}: {provider_class.token_help}")
        token = prompter.ask_secret(provider_class.token_label, server.token, required=True)
        REDACTOR.add(token)
        verify_ssl = server.verify_ssl
        if url.startswith("https://"):
            verify_ssl = prompter.confirm(
                "Verify its TLS certificate? Say no only for a self-signed one you trust",
                server.verify_ssl,
            )
        server = replace(server, url=url, token=token, verify_ssl=verify_ssl)

        prompter.say("  Connecting…")
        provider = create_provider(name, server, http)
        libraries = provider.list_libraries()
        if libraries is not None:
            prompter.say(
                f"  ✔ Connected to {provider_class.label}: found "
                f"{plural(len(libraries), 'library')} with movies or shows"
            )
            break
        prompter.say(
            f"  ✖ Could not connect to {provider_class.label} (the reason is above). "
            "Check the address and the token."
        )
        if not prompter.confirm("Try again?", True):
            prompter.say("  Continuing without a connection. Check it later with --check.")
            break

    if provider_class.needs_user:
        connected = libraries is not None
        server = replace(
            server, user=ask_user(prompter, provider if connected else None, server.user)
        )
    return server, libraries


def ask_user(prompter, provider, current):
    """Emby: whose watched status counts (picked from the server's users when connected)"""

    users = provider.list_users() if provider else None
    question = "Whose watched videos should be deleted?"
    if users and len(users) == 1:
        prompter.say(f"  Using {users[0].name}'s watched status: the only user on the server.")
        return users[0].name
    if users:
        names = [user.name for user in users]
        matches = [
            index
            for index, user in enumerate(users)
            if current == user.user_id or current.casefold() == user.name.casefold()
        ]
        return names[prompter.choose(question, names, matches[0] if matches else 0)]
    return prompter.ask(
        f"{question} Their user name",
        current if is_set(current) else "",
        check=lambda answer: None if answer else "A user is required.",
    )


def ask_libraries(prompter, config, libraries):
    """Step 3: which libraries"""

    prompter.step(3, "Libraries")
    if libraries:
        current = set()
        for entry in config.libraries:
            matches = match_library(entry, libraries)
            if len(matches) == 1:
                current.add(matches[0])
        chosen = prompter.choose_many(
            "Which libraries should Plexorcist clean?",
            [library.name for library in libraries],
            [index for index, library in enumerate(libraries) if library in current],
        )
        # Names when they are unambiguous, so the file stays readable; ids otherwise
        return tuple(library_reference(libraries[index], libraries) for index in chosen)

    if config.libraries:
        prompter.say(f"  Current libraries: {', '.join(config.libraries)}")
        if prompter.confirm("Keep them?", True):
            return config.libraries
    while True:
        names = prompter.ask_lines("Enter the library names.")
        if names:
            return tuple(names)
        prompter.say("  ✖ Enter at least one library.")


def ask_safety(prompter, config):
    """Step 4: the grace period and the whitelist"""

    prompter.step(4, "What to keep")
    prompter.say(
        "  Videos are deleted only after they've been watched, and only once this much\n"
        "  time has passed since: w(eeks), d(ays), h(ours), m(inutes), such as 1w 2d.\n"
        "  0 deletes them on the next run."
    )
    older_than = prompter.ask(
        "Wait before deleting", config.older_than, check=_config_error_check(parse_older_than)
    )

    prompter.say(
        "\n  The whitelist protects titles from deletion: a movie, a whole series,\n"
        '  or one episode written "Series - Episode". Matching ignores case.'
    )
    whitelist = config.whitelist
    if whitelist:
        prompter.say(f"  Current whitelist: {', '.join(whitelist)}")
        if not prompter.confirm("Keep it as it is?", True):
            whitelist = tuple(prompter.ask_lines("Enter the new whitelist."))
    elif prompter.confirm("Protect some titles?", False):
        whitelist = tuple(prompter.ask_lines("Enter the titles to protect."))
    return older_than, whitelist


def ask_notifications(prompter, config):
    """Step 5: optional notifications"""

    prompter.step(5, "Notifications (optional)")
    prompter.say("  Get a message listing what was deleted.")
    pushbullet_key = prompter.ask_secret(
        "Pushbullet access token (pushbullet.com > Settings)", config.pushbullet_key
    )
    ifttt_webhook = prompter.ask_secret(
        "IFTTT webhook URL",
        config.ifttt_webhook,
        check=_config_error_check(lambda value: validate_webhook(value, "It")),
    )
    REDACTOR.add(pushbullet_key, ifttt_webhook)
    return pushbullet_key, ifttt_webhook


def summarize(prompter, config):
    """Print the new settings, without secrets"""

    server = config.server
    provider_class = PROVIDERS[config.provider]

    def state(value):
        return "on" if is_set(value) else "off"

    rows = [
        ("Media server", f"{provider_class.label} at {server.url}"),
        (provider_class.token_label, "set" if is_set(server.token) else "missing"),
    ]
    if provider_class.needs_user:
        rows.append(("User", server.user or "missing"))
    rows += [
        ("Libraries", ", ".join(config.libraries)),
        ("Wait before deleting", "no wait" if config.older_than == "0" else config.older_than),
        ("Whitelist", ", ".join(config.whitelist) or "nothing"),
        ("Pushbullet", state(config.pushbullet_key)),
        ("IFTTT", state(config.ifttt_webhook)),
    ]
    width = max(len(label) for label, _ in rows)
    prompter.say("\n  Summary\n  ───────")
    for label, value in rows:
        prompter.say(f"  {label:<{width}}  {value}")
    prompter.say()


def ask_everything(prompter, config, http):
    """Run every step and return the new config (nothing is saved yet)"""

    name = ask_provider(prompter, config)
    server, libraries = ask_server(prompter, config, name, http)
    chosen_libraries = ask_libraries(prompter, config, libraries)
    older_than, whitelist = ask_safety(prompter, config)
    pushbullet_key, ifttt_webhook = ask_notifications(prompter, config)
    return replace(
        config,
        provider=name,
        servers={**config.servers, name: server},
        libraries=chosen_libraries,
        older_than=older_than,
        whitelist=whitelist,
        pushbullet_key=pushbullet_key,
        ifttt_webhook=ifttt_webhook,
    )


def load_starting_point(path):
    """The current config (migrating a 1.x INI file), or the defaults if there is none

    Raises:
        ConfigError: If an existing config is invalid: it is not overwritten
    """

    try:
        return read_config(find_config(path))
    except ConfigNotFoundError:
        return default_config(older_than="1d")


def run(path, prompter=None, http=None):
    """Run the wizard and save the result to path

    Returns:
        int: The process exit code
    """

    prompter = prompter or Prompter()
    yaml_path = yaml_path_for(path)
    try:
        config = load_starting_point(path)
    except ConfigError as err:
        LOGGER.error("%s\nFix it by hand, or move it away to start over.", err)
        return EXIT_CONFIG

    prompter.say(WELCOME)
    try:
        new_config = ask_everything(prompter, config, http or HttpClient(config.timeout))
        summarize(prompter, new_config)
        if not prompter.confirm(f"Save this to {yaml_path}?", True):
            prompter.say("  Nothing was saved.")
            return EXIT_CONFIG
    except (KeyboardInterrupt, EOFError):
        prompter.say(INTERRUPTED)
        return EXIT_CONFIG

    try:
        write_config(yaml_path, new_config)
    except OSError as err:
        LOGGER.error("Cannot write %s: %s", yaml_path, err)
        return EXIT_CONFIG
    LOGGER.info("Config file %s has been saved", yaml_path)
    prompter.say(FAREWELL)
    prompter.say(f"  Saved to {yaml_path}. You can also edit that file by hand.")
    prompter.say("  Next, preview what would be deleted with: plexorcist.py --dry-run\n")
    return EXIT_OK

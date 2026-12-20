"""The one HTTP session every request goes through"""

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from exorcist.log import LOGGER

# Retry reads that hit a restarting server. Deletions and notifications are
# never retried: a retry after a timeout could act twice.
READ_RETRIES = Retry(
    total=2,
    backoff_factor=1,
    status_forcelist=(502, 503, 504),
    allowed_methods=frozenset({"GET"}),
    raise_on_status=False,
)


class HttpClient:  # pylint: disable=too-few-public-methods
    """A requests session with a timeout, retries for reads, and no redirects"""

    def __init__(self, timeout=30):
        """
        Args:
            timeout (int): Seconds to wait for each HTTP request
        """

        self.timeout = timeout
        self.session = requests.Session()
        adapter = HTTPAdapter(max_retries=READ_RETRIES)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

    def request(  # pylint: disable=too-many-arguments
        self, method, url, *, headers=None, params=None, json=None, verify=True
    ):
        """Make an HTTP request

        TLS certificates are verified unless verify=False is passed explicitly.
        Redirects are not followed: requests would forward headers such as
        X-Plex-Token to wherever the redirect points.

        Returns:
            requests.Response | None: The response, or None if the request failed
        """

        try:
            response = self.session.request(
                method.upper(),
                url,
                headers=headers,
                params=params,
                json=json,
                timeout=self.timeout,
                verify=verify,
                allow_redirects=False,
            )
        except requests.exceptions.RequestException as err:
            LOGGER.error("Request failed: %s", err)
            return None

        if response.is_redirect:
            LOGGER.error(
                "Request to %s was redirected to %s: use that address in the config",
                url,
                response.headers.get("Location", "another address"),
            )
            return None
        try:
            response.raise_for_status()
        except requests.exceptions.HTTPError as err:
            hint = (
                " (check the token or API key in the config)"
                if response.status_code in (401, 403)
                else ""
            )
            LOGGER.error("Request failed: %s%s", err, hint)
            return None
        return response

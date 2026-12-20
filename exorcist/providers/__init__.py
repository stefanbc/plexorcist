"""Media server providers

To add one: subclass MediaProvider in a new module, set its class attributes,
implement its abstract methods, and register it in PROVIDERS. The config file,
the wizard and the engine pick it up from here.
"""

from exorcist.providers.base import (
    Library,
    MediaItem,
    MediaProvider,
    ServerConfig,
    User,
    library_reference,
    match_library,
)
from exorcist.providers.emby import EmbyProvider
from exorcist.providers.plex import PlexProvider

PROVIDERS = {provider.name: provider for provider in (PlexProvider, EmbyProvider)}

__all__ = [
    "PROVIDERS",
    "Library",
    "MediaItem",
    "MediaProvider",
    "ServerConfig",
    "User",
    "create_provider",
    "library_reference",
    "match_library",
]


def create_provider(name, server, http):
    """Build the provider called name (a key of PROVIDERS)"""

    return PROVIDERS[name](server, http)

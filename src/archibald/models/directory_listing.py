"""DirectoryListing: the folders and services a server lists."""

from __future__ import annotations

from dataclasses import dataclass

from archibald.models.service_info import ServiceInfo


@dataclass(frozen=True)
class DirectoryListing:
    """What a server's services directory lists.

    Attributes:
        folders: Folder names, as the server lists them. Every folder is
            listed, including those the caller can't read.
        services: The services, in the server's order: the root's first,
            then each folder's.
        inaccessible_folders: Folders that answered 499 or 403, so their
            services are missing from *services*.
    """

    folders: tuple[str, ...]
    services: tuple[ServiceInfo, ...]
    inaccessible_folders: tuple[str, ...] = ()

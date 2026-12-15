"""DirectoryOperation: list a server's services directory, one level or all of it."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from archibald.errors import fetch_all_or_raise
from archibald.exceptions import (
    AuthorizationError,
    InvalidParameterError,
    TokenMissingError,
)
from archibald.models.directory_listing import DirectoryListing
from archibald.models.service_info import ServiceInfo

if TYPE_CHECKING:
    from archibald.server import Server


class DirectoryOperation:
    """List a server's ``rest/services``: the root, one folder, or everything.

    Holds a reference to its owning server to access the client and server
    root. Instantiated once at Server.__init__ time.
    """

    _FOLDER_PATTERN = re.compile(r"\w+", re.ASCII)

    def __init__(self, server: Server) -> None:
        self._server = server
        self._endpoint = f"{server._server_url}/rest/services"

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def execute(
        self, folder: str | None = None, *, all_folders: bool = False
    ) -> DirectoryListing:
        """List the root or one folder, or the root and every folder in it.

        Args:
            folder: A folder name; None for the root.
            all_folders: Also list every folder the root lists, concurrently,
                and combine them. A folder that answers 499 or 403 is skipped
                and named in ``inaccessible_folders``. Only from the root.

        Returns:
            The listing. A folder lists no folders; a server with no folders
            (ArcGIS Online) lists none either. With *all_folders*, the root's
            folders, and the services of the root and each readable folder, in
            the server's order.

        Raises:
            InvalidParameterError: If *folder* isn't letters, digits and
                underscores, or is given with *all_folders*. No request is
                sent.
            Exception: With *all_folders*, any other failing folder's error,
                with its original type and a note naming the folder. The
                remaining requests are cancelled.
        """
        if folder is not None and all_folders:
            raise InvalidParameterError(
                f"Can't list all folders from folder {folder!r}: folders are one "
                "level deep, so all_folders lists from the root only."
            )
        listing = await self._get_listing(folder)
        if not all_folders:
            return listing
        return await self._fetch_folders(listing)

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    async def _fetch_folders(self, root: DirectoryListing) -> DirectoryListing:
        """Return *root* with the services of each folder it lists added.

        Folders are fetched concurrently and kept in the root's order. A folder
        that answers 499 or 403 is skipped and named in
        ``inaccessible_folders``.

        Raises:
            Exception: Any other failing folder's error, with its original type
                and a note naming the folder. The remaining requests are
                cancelled.
        """

        async def fetch(folder: str) -> DirectoryListing | None:
            try:
                return await self._get_listing(folder)
            except (TokenMissingError, AuthorizationError):
                return None

        listings = await fetch_all_or_raise(
            fetch,
            root.folders,
            describe=lambda _, folder: (
                f"folder {folder!r} on {self._server._server_url}"
            ),
        )
        return DirectoryListing(
            folders=root.folders,
            services=root.services
            + tuple(
                service
                for listing in listings
                if listing
                for service in listing.services
            ),
            inaccessible_folders=tuple(
                folder
                for folder, listing in zip(root.folders, listings, strict=True)
                if listing is None
            ),
        )

    async def _get_listing(self, folder: str | None) -> DirectoryListing:
        """Return the listing of the root or *folder*, from one request.

        Raises:
            InvalidParameterError: If *folder* isn't letters, digits and
                underscores.
        """
        response = await self._server._client.get(
            endpoint=self._resolve_folder_endpoint(folder)
        )
        body = response.json()
        return DirectoryListing(
            folders=tuple(body.get("folders") or ()),
            services=tuple(
                ServiceInfo._from_esri(entry, self._endpoint)
                for entry in body.get("services") or ()
            ),
        )

    def _resolve_folder_endpoint(self, folder: str | None) -> str:
        """Return the endpoint of the root or *folder*, after checking its name.

        Folder names go into the request path, so a '/' or '..' could reach a
        different endpoint with the token. ArcGIS allows only letters, digits
        and underscores.

        Raises:
            InvalidParameterError: If *folder* isn't letters, digits and
                underscores.
        """
        if folder is None:
            return self._endpoint
        if not self._FOLDER_PATTERN.fullmatch(folder):
            raise InvalidParameterError(
                f"Invalid folder {folder!r}: expected a folder name of letters, "
                "digits and underscores, as Server.folders() lists them."
            )
        return f"{self._endpoint}/{folder}"

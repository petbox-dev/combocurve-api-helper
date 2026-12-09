from typing import Optional, cast

from .base import APIBase, Item, ItemList, WriteResponse

GET_LIMIT = 200
WRITE_LIMIT = 500  # records per POST/PUT (C# SDK docs, read 2026-12-08)


class OwnershipQualifiers(APIBase):
    ######
    # URLs
    ######

    def get_ownership_qualifiers_url(self, filters: Optional[dict[str, str]] = None) -> str:
        """
        Returns the API url for ownership qualifiers.
        """
        url = f'{self.API_BASE_URL}/ownership-qualifiers'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_ownership_qualifier_by_id_url(self, ownership_qualifier_id: str) -> str:
        """
        Returns the API url for a specific ownership qualifier from its id.
        """
        base_url = self.get_ownership_qualifiers_url()
        return f'{base_url}/{ownership_qualifier_id}'

    ###########
    # API calls
    ###########

    def get_ownership_qualifiers(self, filters: Optional[dict[str, str]] = None) -> ItemList:
        """
        Returns a list of ownership qualifiers. Distinct from scenario
        qualifiers (see the scenarios methods).

        https://docs.api.combocurve.com/api/get-ownership-qualifiers

        The example response is large; see it on the docs page linked above.
        """
        url = self.get_ownership_qualifiers_url(filters)
        params = {'take': GET_LIMIT}
        return self._get_items(url, params)

    def count_ownership_qualifiers(self, filters: Optional[dict[str, str]] = None) -> int:
        """
        Returns the number of ownership qualifiers matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).

        https://docs.api.combocurve.com/api/head-ownership-qualifiers
        """
        return self._count_items(self.get_ownership_qualifiers_url(filters))

    def get_ownership_qualifier_by_id(self, ownership_qualifier_id: str) -> Item:
        """
        Returns a specific ownership qualifier from its id.

        https://docs.api.combocurve.com/api/get-ownership-qualifiers-by-id

        The example response is large; see it on the docs page linked above.
        """
        url = self.get_ownership_qualifier_by_id_url(ownership_qualifier_id)
        return self._get_items(url)[0]

    def post_ownership_qualifiers(self, data: ItemList) -> list[WriteResponse]:
        """
        Creates one or more ownership qualifiers.

        A `data` of more than 500 ownership qualifiers is sent in requests of 500, one envelope per request.

        https://docs.api.combocurve.com/api/post-ownership-qualifiers

        The example request and response are large; see them on the docs page linked above.
        """
        url = self.get_ownership_qualifiers_url()
        return cast('list[WriteResponse]', self._post_items(url, data, WRITE_LIMIT))

    def put_ownership_qualifiers(self, data: ItemList) -> list[WriteResponse]:
        """
        Upserts one or more ownership qualifiers.

        A `data` of more than 500 ownership qualifiers is sent in requests of 500, one envelope per request.

        https://docs.api.combocurve.com/api/put-ownership-qualifiers

        The example request and response are large; see them on the docs page linked above.
        """
        url = self.get_ownership_qualifiers_url()
        return cast('list[WriteResponse]', self._put_items(url, data, WRITE_LIMIT))

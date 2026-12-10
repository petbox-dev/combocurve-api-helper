from typing import Optional, cast

from requests.structures import CaseInsensitiveDict

from .base import LIST_SORT_ORDER, APIBase, Item, ItemList, WriteResponse

GET_LIMIT = 200
POST_LIMIT = 200  # records per POST (C# SDK docs, read 2026-12-08)


class Projects(APIBase):
    ######
    # URLs
    ######

    def get_projects_url(self, filters: Optional[dict[str, str]] = None) -> str:
        """
        Returns the API url for projects.
        """
        url = f'{self.API_BASE_URL}/projects'
        if filters is None:
            return url

        url += self._build_params_string(filters)
        return url

    def get_project_by_id_url(self, project_id: str) -> str:
        """
        Returns the API url for a specific project from its project id.
        """
        base_url = self.get_projects_url()
        return f'{base_url}/{project_id}'

    ###########
    # API calls
    ###########

    def get_projects(self, filters: Optional[dict[str, str]] = None) -> ItemList:
        """
        Returns a list of projects.

        https://docs.api.combocurve.com/api/get-projects

        Example response:
        [
            {
                "createdAt": "2020-01-01",
                "id": "5e272d38b78910dd2a1bd691",
                "name": "Example",
                "updatedAt": "2020-01-01"
            }
        ]
        """
        url = self.get_projects_url(filters)
        params = {'take': GET_LIMIT}
        projects = self._get_items(url, params=params)

        return self._keysort(projects, LIST_SORT_ORDER)

    def count_projects(self, filters: Optional[dict[str, str]] = None) -> int:
        """
        Returns the number of projects matching `filters`, from the
        `X-Query-Count` header of a HEAD request (no documents are fetched).

        https://docs.api.combocurve.com/api/head-projects
        """
        return self._count_items(self.get_projects_url(filters))

    def post_projects(self, data: ItemList) -> list[WriteResponse]:
        """
        Creates a new project.

        A `data` of more than 200 projects is sent in requests of 200, one envelope per request.

        https://docs.api.combocurve.com/api/post-projects

        Example request:
        [
            {
                "name": "Example"
            }
        ]

        Example response:
        {
            "generalErrors": [
                {
                    "name": "Example",
                    "message": "string",
                    "location": "string"
                }
            ],
            "results": [
                {
                    "status": "string",
                    "code": 123,
                    "name": "Example",
                    "id": "5e272d38b78910dd2a1bd691",
                    "errors": [
                        {
                            "name": "Example",
                            "message": "string",
                            "location": "string"
                        }
                    ]
                }
            ],
            "failedCount": 123,
            "successCount": 123
        }
        """
        url = self.get_projects_url()
        projects = cast('list[WriteResponse]', self._post_items(url, data, POST_LIMIT))

        return projects

    def get_project_by_id(self, id: str) -> Item:
        """
        Returns a specific project from its project id.

        https://docs.api.combocurve.com/api/get-project-by-id

        Example response:
        {
            "createdAt": "2020-01-01",
            "id": "5e272d38b78910dd2a1bd691",
            "name": "Example",
            "updatedAt": "2020-01-01"
        }
        """
        url = self.get_project_by_id_url(id)
        projects = self._get_items(url)

        return projects[0]

    # Provenance: the 204 with an empty body was observed on 2026-11-22.
    def delete_project_by_id(self, id: str) -> CaseInsensitiveDict[str]:
        """
        Deletes a specific project from its project id.

        The route answers success with 204 and an empty body, so this returns the response
        headers, like the other deletes by id. Before this change it parsed the empty body and raised
        `JSONDecodeError` after the project was already deleted.

        https://docs.api.combocurve.com/api/delete-project-by-id

        Returns the headers from the delete response.
        """
        url = self.get_project_by_id_url(id)
        return self._delete_headers(url)

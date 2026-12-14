from collections.abc import Sequence
from typing import Optional, Union, cast

from requests.structures import CaseInsensitiveDict

from .base import JOB_POLL_SECONDS, JOB_WAIT_TIMEOUT_SECONDS, APIBase, Item, ItemList, QueryFilters, WriteResponse

WRITE_CHUNKSIZE = 500  # records per POST/PUT/PATCH request on the plans routes (ComboCurve release note 48.1)
PROMOTE_WELL_LIMIT = 1000  # wellIds per promote-wells request (route description in the Postman collection)


# Provenance: 2026-12-08. The dev tenant answered every inventory route with 404; the production tenant answered
# the plan list and count with 200 and held no inventory plans, so nothing else of this class was read live. The
# shapes and limits below come from the Postman collection and the ComboCurve 48.1 release note.
class InventoryPlans(APIBase):
    """
    Inventory plans of a project (ComboCurve release 48.1). A plan is a named, colored group of proposed
    wells; it carries `id`, `name`, `color`, `enabled`, `dsuName`, `wells` (one `{wellId, promotionStatus}`
    entry per well; `promotionStatus` is `pending`, `done` or `failed`), `scenarioIds` (the inventory
    scenarios that hold the plan), `createdBy`, `createdAt` and `updatedAt`.

    A plan is created empty. Wells reach it through the proposed wells routes (`ProposedWells`), which
    reference the plan; this module creates, renames, recolors, enables, deletes and promotes plans.
    Plan names are unique in the project. The create, replace and bulk update routes take up to 500
    records per request and report a failed record in its own result while the other records are written.

    Only the list and count calls have answered live, and they found no inventory plans, so the behavior
    below is the Postman collection's and the release note's, not verified live.
    """

    ######
    # URLs
    ######

    def get_project_inventory_plans_url(self, project_id: str, filters: Optional[QueryFilters] = None) -> str:
        """
        Returns the API url of a project's inventory plans. `filters` become the query string: `name`,
        `enabled`, `createdAt`, `updatedAt`, `sort`, `take`, `skip` and `cursor`.
        Route: /v1/projects/{projectId}/inventory/plans
        """
        url = f'{self.API_BASE_URL}/projects/{project_id}/inventory/plans'
        if filters is None:
            return url

        return url + self._build_params_string(filters)

    def get_project_inventory_plan_by_id_url(self, project_id: str, plan_id: str) -> str:
        """
        Returns the API url of one inventory plan, from its id.
        Route: /v1/projects/{projectId}/inventory/plans/{id}
        """
        return f'{self.get_project_inventory_plans_url(project_id)}/{plan_id}'

    def get_project_inventory_plan_promote_wells_url(self, project_id: str, plan_id: str) -> str:
        """
        Returns the API url that promotes wells of an inventory plan.
        Route: /v1/projects/{projectId}/inventory/plans/{id}/promote-wells
        """
        return f'{self.get_project_inventory_plan_by_id_url(project_id, plan_id)}/promote-wells'

    def get_project_inventory_plan_promote_wells_job_url(self, project_id: str, plan_id: str, job_id: str) -> str:
        """
        Returns the API url of one promote-wells job of an inventory plan, from its job id.
        Route: /v1/projects/{projectId}/inventory/plans/{id}/promote-wells/{jobId}
        """
        return f'{self.get_project_inventory_plan_promote_wells_url(project_id, plan_id)}/{job_id}'

    ###########
    # API calls
    ###########

    def count_project_inventory_plans(self, project_id: str, filters: Optional[QueryFilters] = None) -> int:
        """
        Returns the number of the project's inventory plans matching `filters`, from the `X-Query-Count`
        header of a HEAD request (no plans are fetched).

        https://docs.api.combocurve.com/api/head-project-inventory-plans
        """
        return self._count_items(self.get_project_inventory_plans_url(project_id, filters))

    # Provenance: 2026-12-08. One tenant answered every inventory route with 404; another answered this list with 200
    # but held no plans, so the key order of a plan could not be observed.
    def get_project_inventory_plans(self, project_id: str, filters: Optional[QueryFilters] = None) -> ItemList:
        """
        Returns the project's inventory plans, each with all of its wells and their promotion status and the
        ids of the inventory scenarios that hold it. `filters` take `name`, `enabled`, `createdAt`,
        `updatedAt`, `sort` (one field, `-` prefix for descending), `take`, `skip` and `cursor`.

        The route pages with a cursor by default (a page holds at most 25 plans) and answers 400 to `skip`
        together with `cursor`. Every page is followed through the `Link` header the response carries, so
        no `cursor` is needed; the helper sends no `take` unless `filters` has one, because the route's
        maximum `take` is not documented. A `cursor` works only in the default order, and the API ignores
        it under another `sort`. Plans come back in the API's order (oldest first by default), not
        re-sorted: the live key order of a plan was not verified.

        https://docs.api.combocurve.com/api/get-project-inventory-plans
        """
        return self._get_items(self.get_project_inventory_plans_url(project_id, filters))

    def post_project_inventory_plans(self, project_id: str, data: Union[Item, ItemList]) -> list[WriteResponse]:
        """
        Creates empty inventory plans in the project. Each record of `data` needs `name` (unique in the
        project, also across the records of the request); `color` and `enabled` are optional. Add wells
        to a plan with the proposed wells routes. A plan created here shows in Inventory Management
        Review with the Imported chip. A record that fails validation is reported in its own result
        and the other records are written.

        The route takes at most 500 records per request, so a longer `data` is split into requests of 500
        (`WRITE_CHUNKSIZE`); one 207 envelope comes back per request. A single record may be passed as a
        dict. Raises `ValueError` before sending for an empty `data`.

        https://docs.api.combocurve.com/api/post-project-inventory-plans
        """
        records = self._records_from(data, 'inventory plan')
        url = self.get_project_inventory_plans_url(project_id)
        return cast('list[WriteResponse]', self._post_items(url, records, chunksize=WRITE_CHUNKSIZE))

    def put_project_inventory_plans(self, project_id: str, data: Union[Item, ItemList]) -> list[WriteResponse]:
        """
        Creates or updates inventory plans of the project by name. A record whose `name` an existing plan
        has exactly updates that plan (`color`, `enabled`); any other name creates a plan, as POST does. The
        name of an existing plan does not change here: use `patch_project_inventory_plans` to rename. A
        record that fails validation is reported in its own result and the other records are written.

        Chunked in requests of 500 records (`WRITE_CHUNKSIZE`), one 207 envelope per request. A single
        record may be passed as a dict. Raises `ValueError` before sending for an empty `data`.

        https://docs.api.combocurve.com/api/put-project-inventory-plans
        """
        records = self._records_from(data, 'inventory plan')
        url = self.get_project_inventory_plans_url(project_id)
        return cast('list[WriteResponse]', self._put_items(url, records, chunksize=WRITE_CHUNKSIZE))

    def patch_project_inventory_plans(self, project_id: str, data: Union[Item, ItemList]) -> list[WriteResponse]:
        """
        Updates the `name`, `color` and `enabled` state of inventory plans. Each record of `data` needs the
        `id` of its plan; a field that is not sent stays as it is. A record that fails validation is
        reported in its own result and the other records are written.

        Chunked in requests of 500 records (`WRITE_CHUNKSIZE`), one 207 envelope per request. A single
        record may be passed as a dict. Raises `ValueError` before sending for an empty `data` or a record
        with no `id`.

        https://docs.api.combocurve.com/api/patch-project-inventory-plans
        """
        records = self._records_from(data, 'inventory plan')
        for index, record in enumerate(records):
            if self._is_blank(record.get('id')):
                raise ValueError(f'every inventory plan record needs an id; this one has none: {sorted(record)}')
            # Checked, then sent as given: the caller's record is not modified.
            self._require_id_type(record.get('id'), f'data[{index}].id')
        url = self.get_project_inventory_plans_url(project_id)
        return cast('list[WriteResponse]', self._patch_items(url, records, chunksize=WRITE_CHUNKSIZE))

    def get_project_inventory_plan_by_id(self, project_id: str, plan_id: str) -> Item:
        """
        Returns one inventory plan of the project from its id; a plan of another project answers 404.

        https://docs.api.combocurve.com/api/get-project-inventory-plan-by-id
        """
        return self._get_items(self.get_project_inventory_plan_by_id_url(project_id, plan_id))[0]

    def patch_project_inventory_plan_by_id(self, project_id: str, plan_id: str, data: Item) -> Item:
        """
        Updates the `name`, `color` and `enabled` state of one inventory plan; a field that is not sent stays
        as it is. The plan is the one in the path, so an `id` in `data` is ignored by the route. Returns the
        one result object (`status`, `code`, `id`, `errors`).

        https://docs.api.combocurve.com/api/patch-project-inventory-plan-by-id
        """
        return self._send_for_item('patch', self.get_project_inventory_plan_by_id_url(project_id, plan_id), data)

    def delete_project_inventory_plan_by_id(self, project_id: str, plan_id: str) -> CaseInsensitiveDict[str]:
        """
        Deletes one inventory plan from its id, with all of its wells, as the app does: a well of the plan
        that was promoted to a project well is deleted too. An id that is not a plan of the project
        deletes nothing. A blank `plan_id` is refused with `ValueError` before sending. Returns the headers
        of the 204 response.

        https://docs.api.combocurve.com/api/delete-project-inventory-plan-by-id
        """
        return self._delete_headers(self.get_project_inventory_plan_by_id_url(project_id, plan_id))

    def post_project_inventory_plan_promote_wells(self, project_id: str, plan_id: str, well_ids: Sequence[str]) -> Item:
        """
        Promotes wells of an inventory plan to project wells, as the app does. `well_ids` are the `wellId`
        values of the plan's `wells` (at most 1,000 per request; `ValueError` before sending for none, an
        empty id, or more). Returns at once `{jobId, willCreate, willSkip}`: `willCreate` lists the wells
        that will be promoted and `willSkip` the others with a reason (a well already promoted, or being
        promoted, is skipped and never promoted twice). The promotion runs in the background: follow it
        with `get_project_inventory_plan_promote_wells_job` or `wait_for_project_inventory_plan_promote_wells_job`.
        When no well can be promoted nothing starts and `jobId` is null.

        Deleting a promoted project well sends it back to proposed (ComboCurve release note 48.1).

        https://docs.api.combocurve.com/api/post-project-inventory-plan-promote-wells
        """
        well_id_list = self._require_id_sequence(well_ids, 'well_ids')
        self._require_at_most(len(well_id_list), PROMOTE_WELL_LIMIT, 'well_ids', 'wells')
        url = self.get_project_inventory_plan_promote_wells_url(project_id, plan_id)
        return self._send_for_item('post', url, {'wellIds': well_id_list})

    def get_project_inventory_plan_promote_wells_job(self, project_id: str, plan_id: str, job_id: str) -> Item:
        """
        Returns the status of a promotion started with `post_project_inventory_plan_promote_wells`: `jobId`,
        `planId`, `status` (`pending` or `running` until it ends, then `successful` or `failed`), `message`,
        `createdAt`, `updatedAt`, `createdCount`, `skippedCount`, `failedCount` and the `skipped` and
        `failed` lists of `{wellId, reason}`. The counts are null and the lists empty until the promotion
        ends; the lists hold only a sample of the wells, and the counts cover all of them. A well the request
        skipped is not in the job.

        https://docs.api.combocurve.com/api/get-project-inventory-plan-promote-wells-job
        """
        url = self.get_project_inventory_plan_promote_wells_job_url(project_id, plan_id, job_id)
        return self._get_items(url)[0]

    def wait_for_project_inventory_plan_promote_wells_job(
        self,
        project_id: str,
        plan_id: str,
        job_id: str,
        timeout_seconds: float = JOB_WAIT_TIMEOUT_SECONDS,
        poll_seconds: float = JOB_POLL_SECONDS,
    ) -> Item:
        """
        Polls `get_project_inventory_plan_promote_wells_job` at growing intervals from `poll_seconds` until the job is
        no longer `pending` or `running`, and returns it; check its `status` (`successful` or `failed`) and counts.
        Raises `TimeoutError` when it has not finished within `timeout_seconds`. Not an API route: it calls
        the job route repeatedly.
        """
        return self._wait_for_job(
            lambda: self.get_project_inventory_plan_promote_wells_job(project_id, plan_id, job_id),
            timeout_seconds,
            poll_seconds,
            f'promote-wells job {job_id}',
        )

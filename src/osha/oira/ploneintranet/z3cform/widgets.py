from copy import copy
from osha.oira.behaviors.related_images import ImageWithCaption
from osha.oira.behaviors.related_images import RelatedImagesField
from osha.oira.ploneintranet.interfaces import IQuaiveForm
from plone import api
from urllib.parse import quote
from z3c.form.interfaces import IDataConverter
from z3c.form.interfaces import IFieldWidget
from z3c.form.interfaces import IMultiWidget
from z3c.form.interfaces import NO_VALUE
from z3c.form.object import ObjectWidget
from z3c.form.object import ObjectWidgetValue
from z3c.form.widget import FieldWidget
from z3c.form.widget import MultiWidget
from zope.interface import implementer
from zope.interface import implementer_only
from ZPublisher.HTTPRequest import HTTPRequest


class IRelatedImagesWidget(IMultiWidget):
    """Marker interface for the related images widget."""


@implementer_only(IRelatedImagesWidget)
class RelatedImagesWidget(MultiWidget):
    """Edit the stored risk gallery from OiRA or Quaive."""

    @property
    def gallery_uids(self) -> str:
        """Snapshot the stored entry UIDs so Save can detect later additions."""
        return " ".join(entry.uid for entry in self.context.related_images or ())

    @property
    def picker_url(self) -> str:
        """Build the Image Bank picker URL from the risk's path below sectors."""
        root = api.portal.get().sectors.getPhysicalPath()
        path = "/".join(
            quote(part, safe="") for part in self.context.getPhysicalPath()[len(root) :]
        )

        # Quaive supplies its Creator app URL when it renders the OiRA form.
        return f"OIRA_CREATOR_APP_URL/@@panel-select-image-image-bank/{path}#pat-modal-panel-space"

    def replace_picker_url(self, entry: ImageWithCaption) -> str:
        """Open the picker with the UID of the stored OiRA entry to replace."""
        url, _, fragment = self.picker_url.partition("#")
        return f"{url}?gallery_uid={entry.uid}#{fragment}"

    def applyValue(
        self, widget: ObjectWidget, value: ObjectWidgetValue = NO_VALUE
    ) -> None:
        """Expose the stored entry to the row template for its preview and UID."""
        super().applyValue(widget, value)
        widget.gallery_entry = value.originalValue if value is not NO_VALUE else None

    def extract(
        self, default: list[ObjectWidgetValue] = NO_VALUE
    ) -> list[ObjectWidgetValue]:
        """Combine the submitted rows with any images added since the form opened.

        A missing gallery submission returns z3c.form's ``NO_VALUE`` sentinel.
        A submitted gallery can be empty when the editor removes every row.
        """
        values = super().extract(default)
        if values is NO_VALUE:
            return values

        rows, unmatched = self._match_submitted_rows(values)
        result = self._order_submitted_rows(rows)

        # Only unmatched entries present in the original snapshot could have
        # been removed by this editor. Keep entries that were added later.
        original_uids = self.request.form.get(f"{self.name}-gallery-uids")
        if isinstance(original_uids, str):
            snapshot = set(original_uids.split())
            added = [entry for uid, entry in unmatched.items() if uid not in snapshot]
            if added:
                result.extend(IDataConverter(self).toWidgetValue(added))

        return result

    def _match_submitted_rows(
        self, values: list[ObjectWidgetValue]
    ) -> tuple[dict[int, ObjectWidgetValue], dict[str, ImageWithCaption]]:
        """Match submitted row numbers to stored entries and return unused entries."""
        form = getattr(self.form, "parentForm", self.form)
        is_quaive = IQuaiveForm.providedBy(form)
        gallery = self.context.related_images or []
        unmatched = {entry.uid: entry for entry in gallery}
        rows: dict[int, ObjectWidgetValue] = {}

        for index, value in enumerate(values):
            prefix = f"{self.name}.{index}"
            if value is NO_VALUE or self.request.form.get(f"{prefix}-remove"):
                continue

            # A form re-rendered after a validation error can renumber its rows.
            # The marker carries the stored entry UID across those renders.
            uid = self.request.form.get(f"{prefix}-empty-marker")
            # Forms opened before gallery UIDs used a marker of "1" for each row.
            if uid == "1" and index < len(gallery):
                uid = gallery[index].uid
            entry = unmatched.pop(uid, None) if isinstance(uid, str) else None
            if entry is None:
                continue

            # z3c.form applies changes to originalValue during conversion.
            # A copy keeps those edits out of the stored gallery until Save.
            value.originalValue = copy(entry)
            if is_quaive or value.get("image", NO_VALUE) is NO_VALUE:
                value.pop("image", None)
            else:
                # A file uploaded in OiRA replaces the linked Image Bank copy.
                value.originalValue.source_uid = None
            rows[index] = value

        return rows, unmatched

    def _order_submitted_rows(
        self, rows: dict[int, ObjectWidgetValue]
    ) -> list[ObjectWidgetValue]:
        """Apply the submitted order and keep rows missing from the order field."""
        positions = self.request.form.get(f"{self.name}-position", [])
        if isinstance(positions, str):
            positions = [positions]
        try:
            order = list(map(int, positions))
        except (TypeError, ValueError):
            order = []

        # Deduplicate positions while keeping the first occurrence of each row.
        ordered_indexes = dict.fromkeys([*order, *rows])
        return [rows[index] for index in ordered_indexes if index in rows]


@implementer(IFieldWidget)
def RelatedImagesFieldWidget(
    field: RelatedImagesField, request: HTTPRequest, extra: HTTPRequest | None = None
) -> RelatedImagesWidget:
    """Bind the gallery list field to its widget for this request."""
    if extra is not None:
        request = extra
    return FieldWidget(field, RelatedImagesWidget(request))

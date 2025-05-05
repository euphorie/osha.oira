from copy import copy
from functools import cached_property
from osha.oira.behaviors.related_images import ImageWithCaption
from osha.oira.behaviors.related_images import IRelatedImagesBehavior
from osha.oira.ploneintranet.quaive_edit import GALLERY_FIELD
from osha.oira.ploneintranet.quaive_edit import RiskQuaiveEditForm
from osha.oira.ploneintranet.z3cform.widgets import RelatedImagesWidget
from plone import api
from plone.namedfile.browser import DisplayFile
from plone.namedfile.file import NamedBlobImage
from plone.namedfile.utils import safe_basename
from plone.protect.authenticator import check
from Products.Five import BrowserView
from z3c.form.interfaces import IDataConverter
from zExceptions import Forbidden
from zExceptions import NotFound
from zope.event import notify
from zope.lifecycleevent import Attributes
from zope.lifecycleevent import ObjectModifiedEvent
from ZPublisher.HTTPRequest import FileUpload

import json
import re


class GalleryUploadError(Exception):
    """An expected upload failure that the Creator picker can explain."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


class StoreGalleryImage(BrowserView):
    """Copy an Image Bank image into a new or existing gallery entry."""

    _entry: ImageWithCaption

    @property
    def _source_uid(self) -> str | None:
        """Return the submitted UID of the original image in Quaive's Image Bank.

        Return None if the upload request omits ``source_uid``. Upload
        validation rejects that request with ``invalid_source_uid``.
        """
        return self.request.form.get("source_uid")

    @property
    def _upload(self) -> FileUpload | None:
        """Return the image file submitted for copying into the OiRA gallery."""
        return self.request.form.get("image")

    @property
    def _target_uid(self) -> str | None:
        """Return the OiRA gallery entry UID for Replace, or None for Insert."""
        return self.request.form.get("gallery_uid")

    @cached_property
    def _gallery(self) -> list[ImageWithCaption]:
        """Copy the stored gallery so it can be updated and assigned back to the risk."""
        return list(self.context.related_images or ())

    @cached_property
    def _draft_widget(self) -> RelatedImagesWidget | None:
        """Load the risk edit form's gallery widget for the submitted draft.

        The widget reflects pending caption edits, reordering, and removals.
        Return None if the upload contains no gallery draft.
        """
        name = f"form.widgets.{GALLERY_FIELD}"
        count = self.request.form.get(f"{name}.count")

        if count is None:
            return None

        # The counter includes rows removed from the draft. Bound it by the
        # original gallery snapshot before z3c.form uses it to build widgets.
        snapshot = self.request.form.get(f"{name}-gallery-uids")
        try:
            valid_draft = isinstance(snapshot, str) and 0 <= int(count) <= len(
                snapshot.split()
            )
        except (TypeError, ValueError, OverflowError):
            valid_draft = False

        if not valid_draft:
            raise GalleryUploadError(400, "invalid_gallery_draft")

        edit: RiskQuaiveEditForm = api.content.get_view(
            "quaive-edit", self.context, self.request
        )
        return edit.update_gallery_widget()

    @cached_property
    def _draft_rows(self) -> list[ImageWithCaption] | None:
        """Copy the widget's draft captions without changing the stored entries."""
        draft_widget = self._draft_widget
        if draft_widget is None:
            return None

        # Get the subwidgets of our list field and duplicate them to draw a preview
        rows = []
        for widget in draft_widget.widgets:
            if widget.gallery_entry is None:
                continue

            row = copy(widget.gallery_entry)
            caption = widget.widgets["caption"].value
            if isinstance(caption, str):
                row.caption = caption
            rows.append(row)

        return rows

    def _validate_upload(self) -> None:
        """Check the source UID and file before selecting the gallery entry."""
        source_uid = self._source_uid
        if not isinstance(source_uid, str) or not re.fullmatch(
            "[0-9a-f]{32}", source_uid
        ):
            raise GalleryUploadError(400, "invalid_source_uid")
        upload = self._upload
        if not isinstance(upload, FileUpload) or not upload.filename:
            raise GalleryUploadError(400, "missing_image")

    def _target_index(self) -> int | None:
        """Return the index of the stored OiRA gallery entry to update.

        Insert reuses an existing copy of the selected Image Bank image.
        Return None when Insert needs to create a new gallery entry.

        Replace starts with the gallery entry named in the request. It can
        reuse a copy of the selected image from another entry if that entry
        was removed in the draft. Raise GalleryUploadError if the requested
        entry is missing or the selected image would appear twice.
        """
        gallery = self._gallery
        source_uid = self._source_uid

        # The source UID identifies the original in Quaive. Search the stored
        # gallery so a copy removed from the draft can still be found.
        source_index = next(
            (
                index
                for index, entry in enumerate(gallery)
                if entry.source_uid == source_uid
            ),
            None,
        )

        target_uid = self._target_uid
        if not target_uid:
            # This means we are inserting a new Image in the gallery
            return source_index

        # Replace identifies the target by its OiRA gallery UID, which stays
        # stable when the draft rows are reordered.
        target_index = next(
            (index for index, entry in enumerate(gallery) if entry.uid == target_uid),
            None,
        )
        if target_index is None:
            raise GalleryUploadError(404, "missing_gallery_entry")
        if source_index is None or source_index == target_index:
            return target_index

        # The source is stored in a separate entry. Reusing it requires a
        # draft that omits that row.
        source_entry = gallery[source_index]
        draft_rows = self._draft_rows
        if draft_rows is None or any(row.uid == source_entry.uid for row in draft_rows):
            raise GalleryUploadError(409, "duplicate_image")

        # The draft will show the reused entry at the target's position.
        # Saving the risk removes the old target entry from the gallery.
        return source_index

    def _image_from_upload(self) -> NamedBlobImage:
        """Create a named blob and verify that the upload is an image."""
        upload = self._upload
        filename = safe_basename(upload.filename)
        try:
            if isinstance(filename, bytes):
                filename = filename.decode("utf-8")
            image = NamedBlobImage(upload, filename=filename)
        except ValueError as error:
            raise GalleryUploadError(400, "invalid_image") from error
        if not image.contentType.startswith("image/") or min(image.getImageSize()) <= 0:
            raise GalleryUploadError(400, "invalid_image")
        return image

    def render_draft_gallery(self) -> str:
        """Show the saved copy in the draft without committing captions or removals."""
        entry = self._entry
        target_uid = self._target_uid or entry.uid
        rows = []
        for row in self._draft_rows:
            if row.uid == target_uid:
                updated = copy(entry)
                updated.caption = row.caption
                rows.append(updated)
            else:
                rows.append(row)
        if all(row.uid != entry.uid for row in rows):
            rows.append(entry)
        widget = self._draft_widget
        widget.value = IDataConverter(widget).toWidgetValue(rows)
        return widget.render()

    def render_image_preview(self) -> str:
        """Render the saved image with the template used by the edit form."""
        preview = api.content.get_view(
            "gallery-image-preview", self.context, self.request
        )
        return preview(entry=self._entry)

    def _error_response(self, status: int, code: str) -> str:
        """Report a failure that Quaive can render inside the picker.

        We return a JSON here, the Quaive code will handle that.
        """
        response = self.request.response
        response.setStatus(status)
        response.setHeader("Content-Type", "application/json")
        return json.dumps({"error": code})

    def _store_image(self) -> None:
        """Save the copy in the existing or newly created gallery entry.

        This will:

        - validate the data in the form
        - identify the target entry or create a new one if no target entry is present
        - save the image to the entry
        """
        self._validate_upload()
        target = self._target_index()
        image = self._image_from_upload()
        source_uid = self._source_uid
        gallery = self._gallery

        if target is None:
            # Insert the image in the gallery
            entry = ImageWithCaption(image, source_uid=source_uid)
            gallery.append(entry)
        else:
            # Replace the image in the gallery
            entry = copy(gallery[target])
            entry.image = image
            entry.source_uid = source_uid
            gallery[target] = entry

        self.context.related_images = gallery
        notify(
            ObjectModifiedEvent(
                self.context, Attributes(IRelatedImagesBehavior, "related_images")
            )
        )
        self._entry = entry

    def __call__(self) -> str:
        request = self.request
        response = request.response
        if request.method != "POST":
            response.setStatus(405)
            response.setHeader("Allow", "POST")
            return ""

        # Poor men's authenticator check
        try:
            check(request)
        except Forbidden:
            return self._error_response(403, "invalid_authenticator")

        try:
            # Read the draft against the gallery as it was before the upload.
            draft_rows = self._draft_rows
            self._store_image()
        except GalleryUploadError as error:
            return self._error_response(error.status, error.code)

        if draft_rows is not None and self._target_uid != self._entry.uid:
            markup = self.render_draft_gallery()
        elif self._target_uid:
            markup = self.render_image_preview()
        else:
            response.setStatus(204)
            return ""

        response.setStatus(200)
        response.setHeader("Content-Type", "text/html; charset=utf-8")
        return markup


class GalleryImage(DisplayFile):
    """Serve a stored gallery image with the risk's View permission."""

    def _getFile(self) -> NamedBlobImage:
        for entry in getattr(self.context, "related_images", None) or []:
            if entry.image and entry.uid == self.fieldname:
                return entry.image
        raise NotFound(self, self.fieldname, self.request)

    def get_canonical(self, file: NamedBlobImage) -> str:
        return f"{self.context.absolute_url()}/@@gallery-image/{self.fieldname}"

    def set_headers(self, file: NamedBlobImage) -> None:
        super().set_headers(file)
        self.request.response.setHeader("Cache-Control", "private, no-cache")

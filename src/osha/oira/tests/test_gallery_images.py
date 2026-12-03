from euphorie.content.risk import Risk
from io import BytesIO
from lxml import html
from osha.oira.content.browser.risk import EditForm
from osha.oira.interfaces import IOSHAContentSkinLayer
from osha.oira.testing import OiRAFunctionalTestCase
from osha.oira.testing import OiRAIntegrationTestCase
from PIL import Image
from plone import api
from plone.app.testing import SITE_OWNER_NAME
from plone.app.testing import SITE_OWNER_PASSWORD
from plone.dexterity.utils import createContentInContainer
from plone.protect.authenticator import createToken
from Products.CMFPlone.Portal import PloneSite
from z3c.form.group import Group
from zope.interface import alsoProvides
from ZPublisher.HTTPRequest import FileUpload
from ZPublisher.HTTPRequest import HTTPRequest

import json

GALLERY_FIELD = "IRelatedImagesBehavior.related_images"


def make_image(color: str) -> bytes:
    """Create a small PNG whose bytes differ for each test color."""
    stream = BytesIO()
    Image.new("RGB", (24, 24), color).save(stream, "PNG")
    return stream.getvalue()


def file_upload(image_data: bytes) -> FileUpload:
    """Wrap bytes as the file upload supplied by Zope's multipart parser."""
    upload = FileUpload.__new__(FileUpload)
    upload.filename = "gallery.png"
    upload.file = BytesIO(image_data)
    upload.headers = {}
    return upload


def make_risk(portal: PloneSite) -> Risk:
    """Create a risk at the same depth as a risk edited through Quaive."""
    context = portal.sectors.nl
    for portal_type in ("sector", "surveygroup", "survey", "module", "risk"):
        context = createContentInContainer(
            context,
            f"euphorie.{portal_type}",
            checkConstraints=False,
            title=portal_type,
        )
    return context


class TestGalleryImages(OiRAIntegrationTestCase):
    """Exercise uploads and edits against a risk with the gallery behavior."""

    request: HTTPRequest

    def setUp(self) -> None:
        """Give each test a fresh risk and a request on the OiRA editing layer."""
        super().setUp()
        self.loginAsPortalOwner()
        self.risk = make_risk(self.portal)
        self.request = self.request.clone()
        alsoProvides(self.request, IOSHAContentSkinLayer)

    def store(
        self,
        source_uid: str,
        image_data: bytes,
        **fields: str | list[str] | FileUpload | None,
    ) -> str:
        """Call the upload view with a valid token and optional form overrides."""
        self.request.method = "POST"
        self.request.form = {
            "_authenticator": createToken(),
            "source_uid": source_uid,
            "image": file_upload(image_data),
            **fields,
        }
        return api.content.get_view(
            "quaive-store-gallery-image", self.risk, self.request
        )()

    def gallery_group(self, edit: EditForm) -> Group:
        """Find the fieldset that owns the gallery widget in either edit form."""
        return next(group for group in edit.groups if GALLERY_FIELD in group.widgets)

    def open_edit_form(
        self,
        view_name: str = "quaive-edit",
    ) -> tuple[EditForm, html.HtmlElement]:
        """Render a fresh edit form and return the form and its markup."""
        self.request.method = "GET"
        self.request.form.clear()
        edit = api.content.get_view(view_name, self.risk, self.request)
        return edit, html.fromstring(edit())

    def gallery_preview(self) -> str:
        """Read the first gallery thumbnail URL from a fresh Quaive form."""
        _, markup = self.open_edit_form()
        return markup.xpath(".//*[@id='gallery-images-assessments']//img/@src")[0]

    def extract_gallery_changes(
        self, view_name: str = "quaive-edit"
    ) -> tuple[Group, dict]:
        """Read the submitted gallery changes and return the group that can save them."""
        edit = api.content.get_view(view_name, self.risk, self.request)
        edit.update()

        group = self.gallery_group(edit)
        changed, errors = group.extractData()
        self.assertFalse(errors)
        return group, changed

    def test_quaive_updates_the_source_and_keeps_the_gallery_entry(self) -> None:
        """Keep the OiRA row identity across refreshes and replacements."""
        source_uid = "a" * 32
        self.store(source_uid, make_image("red"), rights="CC BY", creators=["Creator"])

        self.assertEqual(self.request.response.getStatus(), 204)
        (entry,) = self.risk.related_images

        # The copy keeps the source UID and leaves rights and creators in Quaive.
        self.assertFalse(hasattr(entry, "rights"))
        self.assertFalse(hasattr(entry, "creators"))

        entry.caption = "Keep this caption"
        previous_preview = self.gallery_preview()

        # Selecting the same Image Bank source refreshes the stored copy.
        refreshed_image_data = make_image("blue")
        self.store(source_uid, refreshed_image_data)

        (refreshed,) = self.risk.related_images
        self.assertEqual(refreshed.uid, entry.uid)
        self.assertEqual(refreshed.source_uid, source_uid)
        self.assertEqual(refreshed.image.data, refreshed_image_data)

        # A new preview version makes the browser fetch the refreshed image.
        refreshed_preview = self.gallery_preview()
        self.assertNotEqual(previous_preview, refreshed_preview)
        self.assertEqual(
            previous_preview.split("?")[0], refreshed_preview.split("?")[0]
        )

        # Replace changes the source and keeps the gallery row's caption and UID.
        replacement_source_uid = "b" * 32
        replacement_image_data = make_image("orange")
        preview = html.fromstring(
            self.store(
                replacement_source_uid, replacement_image_data, gallery_uid=entry.uid
            )
        )

        self.assertEqual(self.request.response.getStatus(), 200)
        (changed,) = self.risk.related_images
        self.assertEqual(changed.uid, entry.uid)
        self.assertEqual(changed.source_uid, replacement_source_uid)
        self.assertEqual(changed.caption, "Keep this caption")
        self.assertEqual(changed.image.data, replacement_image_data)
        self.assertEqual(preview.get("id"), f"gallery-image-preview-{entry.uid}")
        self.assertEqual(preview.xpath("./img/@src"), [self.gallery_preview()])

        # A source stored in another row is a duplicate when replacing this row.
        self.store(source_uid, refreshed_image_data)
        result = self.store(source_uid, refreshed_image_data, gallery_uid=entry.uid)

        self.assertEqual(self.request.response.getStatus(), 409)
        self.assertEqual(json.loads(result), {"error": "duplicate_image"})
        self.assertEqual(self.risk.related_images[0].source_uid, replacement_source_uid)

    def test_upload_explains_expected_failures(self) -> None:
        """Return the status and error code the picker uses to explain a failure."""
        valid_source_uid = "a" * 32
        valid_image_data = make_image("red")

        cases = (
            ("invalid_source_uid", 400, "invalid", valid_image_data, {}),
            ("missing_image", 400, valid_source_uid, valid_image_data, {"image": None}),
            ("invalid_image", 400, valid_source_uid, b"not an image", {}),
            (
                "missing_gallery_entry",
                404,
                valid_source_uid,
                valid_image_data,
                {"gallery_uid": "b" * 32},
            ),
            (
                "invalid_gallery_draft",
                400,
                valid_source_uid,
                valid_image_data,
                {f"form.widgets.{GALLERY_FIELD}.count": "1"},
            ),
        )

        for code, status, source_uid, image_data, fields in cases:
            with self.subTest(code=code):
                result = self.store(source_uid, image_data, **fields)

                self.assertEqual(self.request.response.getStatus(), status)
                self.assertEqual(
                    self.request.response.getHeader("Content-Type"), "application/json"
                )
                self.assertEqual(json.loads(result), {"error": code})
                self.assertFalse(self.risk.related_images)

    def test_readding_a_draft_removal_preserves_the_rest_of_the_draft(self) -> None:
        """Reuse a removed source while keeping the other edits pending until Save."""
        for hex_digit, color in zip("abcd", ("red", "green", "blue", "orange")):
            self.store(hex_digit * 32, make_image(color))
        first, second, third, fourth = self.risk.related_images

        edit, markup = self.open_edit_form()
        name = self.gallery_group(edit).widgets[GALLERY_FIELD].name
        snapshot = markup.xpath(f".//input[@name='{name}-gallery-uids']/@value")[0]

        # The editor removed the first and third rows, moved the fourth row
        # ahead of the second, and typed a caption without saving yet.
        fields = {
            # Upload interprets the gallery fields independently of form actions.
            "form.buttons.cancel": "Cancel",
            f"{name}.count": "4",
            f"{name}-gallery-uids": snapshot,
            f"{name}-position": ["3", "1"],
            f"{name}.1-empty-marker": second.uid,
            f"{name}.1.widgets.caption": "Unsaved caption",
            f"{name}.3-empty-marker": fourth.uid,
        }

        # Insert restores the selected image at the end of the draft.
        gallery = html.fromstring(self.store("a" * 32, make_image("purple"), **fields))

        self.assertEqual(self.request.response.getStatus(), 200)
        self.assertEqual(
            gallery.xpath(".//input[contains(@name, '-empty-marker')]/@value"),
            [fourth.uid, second.uid, first.uid],
        )
        self.assertEqual(gallery.xpath(".//textarea/text()"), ["Unsaved caption"])

        # Replace rejects a source still in the draft.
        self.store("b" * 32, make_image("green"), gallery_uid=fourth.uid, **fields)
        self.assertEqual(self.request.response.getStatus(), 409)

        # A removed source can take the target row's place in the draft.
        gallery = html.fromstring(
            self.store("a" * 32, make_image("purple"), gallery_uid=second.uid, **fields)
        )

        self.assertEqual(self.request.response.getStatus(), 200)
        self.assertEqual(
            gallery.xpath(".//input[contains(@name, '-empty-marker')]/@value"),
            [fourth.uid, first.uid],
        )
        self.assertEqual(gallery.xpath(".//textarea/text()"), ["Unsaved caption"])
        self.assertEqual(
            [row.uid for row in self.risk.related_images],
            [first.uid, second.uid, third.uid, fourth.uid],
        )

        # Submit the fields from the updated widget just as the risk form does.
        self.request.form = {
            item.get("name"): item.get("value") or item.text or ""
            for item in gallery.xpath(".//input[@name] | .//textarea[@name]")
        }
        self.request.form[f"{name}-position"] = ["0", "1"]
        group, changed = self.extract_gallery_changes()
        group.applyChanges(changed)

        self.assertEqual(
            [row.uid for row in self.risk.related_images], [fourth.uid, first.uid]
        )
        self.assertEqual(self.risk.related_images[-1].caption, "Unsaved caption")

    def test_quaive_caption_and_order_edits_keep_image_sources(self) -> None:
        """Preserve the Image Bank links when Quaive edits captions and row order."""
        first_source_uid = "a" * 32
        second_source_uid = "b" * 32
        self.store(first_source_uid, make_image("red"))
        self.store(second_source_uid, make_image("green"))
        first, second = self.risk.related_images

        edit, markup = self.open_edit_form()
        gallery = markup.xpath(".//*[@id='gallery-images-assessments']")[0]
        self.assertEqual(len(gallery.xpath(".//img")), 2)
        self.assertFalse(gallery.xpath(".//input[@name='pat-sortable-amount']"))
        self.assertFalse(gallery.xpath(".//button[@type='submit']"))
        self.assertIn(
            "/@@panel-select-image-image-bank/nl/", gallery.xpath(".//a")[0].get("href")
        )
        self.assertTrue(
            gallery.xpath(f".//img[contains(@src, '{first.image_copy_url}')]")
        )
        self.assertTrue(
            gallery.xpath(f".//a[contains(@href, 'gallery_uid={first.uid}')]")
        )
        self.assertFalse(gallery.xpath(".//input[contains(@name, 'source_uid')]"))
        widget = self.gallery_group(edit).widgets[GALLERY_FIELD]

        # An older form used positional row markers. Include a posted source
        # UID to check that the editor cannot change the stored source link.
        self.request.method = "POST"
        self.request.form = {
            widget.counterName: "2",
            f"{widget.name}-position": ["1", "0"],
            f"{widget.name}.0-empty-marker": "1",
            f"{widget.name}.0.widgets.caption": "A new caption",
            f"{widget.name}.0.widgets.source_uid": "c" * 32,
            f"{widget.name}.1-empty-marker": "1",
            f"{widget.name}.1.widgets.caption": "Previous image",
        }
        _, changed = self.extract_gallery_changes()

        changed_second, changed_first = changed[GALLERY_FIELD]
        self.assertEqual(changed_second.source_uid, second_source_uid)
        self.assertEqual(changed_second.caption, "Previous image")
        self.assertEqual(changed_first.source_uid, first_source_uid)
        self.assertEqual(changed_first.caption, "A new caption")
        self.assertIs(changed_first.image, first.image)
        self.assertIsNone(first.caption)

    def test_local_image_replacement_detaches_source_and_keeps_url(self) -> None:
        """Keep the download URL when OiRA replaces the blob and clears its source."""
        self.store("a" * 32, make_image("red"))
        (entry,) = self.risk.related_images

        classic, markup = self.open_edit_form("edit")
        widget = self.gallery_group(classic).widgets[GALLERY_FIELD]
        image_name = f"{widget.name}.0.widgets.image"
        uploads = markup.xpath(f".//input[@name='{image_name}'][@type='file']")
        self.assertEqual(
            uploads[0].xpath("ancestor::form[1]/@enctype"), ["multipart/form-data"]
        )
        self.assertFalse(markup.xpath(".//input[contains(@name, 'source_uid')]"))

        # A caption-only submission keeps the original Image Bank link.
        self.request.method = "POST"
        self.request.form = {
            widget.counterName: "1",
            f"{widget.name}.0-empty-marker": "1",
            f"{widget.name}.0.widgets.caption": "Local caption",
            f"{image_name}.action": "nochange",
        }
        _, changed = self.extract_gallery_changes("edit")

        (unchanged,) = changed[GALLERY_FIELD]
        self.assertEqual(unchanged.source_uid, entry.source_uid)
        self.assertEqual(unchanged.caption, "Local caption")

        # Submit a new file through the same row of the OiRA form.
        replacement_image_data = make_image("blue")
        self.request.form.update(
            {
                f"{image_name}.action": "replace",
                image_name: file_upload(replacement_image_data),
            }
        )
        group, changed = self.extract_gallery_changes("edit")
        group.applyChanges(changed)

        (replacement,) = self.risk.related_images
        self.assertIsNone(replacement.source_uid)
        self.assertEqual(replacement.image_copy_url, entry.image_copy_url)
        self.assertEqual(replacement.image.data, replacement_image_data)

        # The old download path now serves the replacement blob.
        view = api.content.get_view("gallery-image", self.risk, self.request)
        view.publishTraverse(self.request, replacement.uid)
        self.assertIs(view._getFile(), replacement.image)
        self.assertIsNotNone(entry.source_uid)

        # The OiRA form also accepts an explicit removal of the replaced row.
        self.request.form[f"{widget.name}.0-empty-marker"] = replacement.uid
        self.request.form[f"{widget.name}.0-remove"] = "1"
        group, changed = self.extract_gallery_changes("edit")
        group.applyChanges(changed)
        self.assertFalse(self.risk.related_images)

    def test_quaive_saves_removals_after_the_form_is_rendered_again(self) -> None:
        """Apply removals by UID after the gallery widget renumbers its rows."""
        self.store("a" * 32, make_image("red"))
        self.store("b" * 32, make_image("green"))
        first, second = self.risk.related_images

        edit, markup = self.open_edit_form()
        name = self.gallery_group(edit).widgets[GALLERY_FIELD].name
        snapshot = markup.xpath(f".//input[@name='{name}-gallery-uids']/@value")[0]
        self.assertEqual(snapshot.split(), [first.uid, second.uid])

        # An upload after the form opens adds a row outside its snapshot.
        self.store("c" * 32, make_image("blue"))
        added = self.risk.related_images[-1]

        # The draft omits the first row. Rendering preserves the new upload.
        self.request.method = "POST"
        self.request.form = {
            f"{name}.count": "2",
            f"{name}-gallery-uids": snapshot,
            f"{name}-position": "1",
            f"{name}.1-empty-marker": second.uid,
            f"{name}.1.widgets.caption": "Keep this caption",
        }
        edit = api.content.get_view("quaive-edit", self.risk, self.request)
        markup = html.fromstring(edit())

        gallery = markup.xpath(".//*[@id='gallery-images-assessments']")[0]
        self.assertEqual(
            gallery.xpath(".//input[contains(@name, '-empty-marker')]/@value"),
            [second.uid, added.uid],
        )
        self.assertEqual(gallery.xpath(".//textarea/text()"), ["Keep this caption"])
        self.assertEqual(len(self.risk.related_images), 3)

        # The second image now has index zero and the new snapshot includes the
        # uploaded row. Omitting the uploaded row this time removes it on Save.
        self.request.form = {
            f"{name}.count": "2",
            f"{name}-gallery-uids": " ".join(
                entry.uid for entry in self.risk.related_images
            ),
            f"{name}.0-empty-marker": second.uid,
            f"{name}.0.widgets.caption": "Keep this caption",
        }
        group, changed = self.extract_gallery_changes()
        group.applyChanges(changed)

        (remaining,) = self.risk.related_images
        self.assertEqual(remaining.uid, second.uid)
        self.assertEqual(remaining.caption, "Keep this caption")

        # Submit an empty gallery using the counter and the last snapshot.
        self.request.form = {
            f"{name}.count": "1",
            f"{name}-gallery-uids": second.uid,
        }
        group, changed = self.extract_gallery_changes()
        group.applyChanges(changed)
        self.assertFalse(self.risk.related_images)

    def test_upload_requires_post(self) -> None:
        """Reject a GET request to the gallery upload endpoint."""
        view = api.content.get_view(
            "quaive-store-gallery-image", self.risk, self.request
        )
        view()
        self.assertEqual(self.request.response.getStatus(), 405)


class TestGalleryUploadCSRF(OiRAFunctionalTestCase):
    """Exercise gallery upload authentication through Zope's multipart publisher."""

    def test_uploads_without_a_valid_token_fail_before_saving(self) -> None:
        """Reject missing or invalid tokens before an upload can save an image."""
        self.loginAsPortalOwner()
        risk = make_risk(self.portal)
        browser = self.get_browser()
        headers = {"Authorization": f"Basic {SITE_OWNER_NAME}:{SITE_OWNER_PASSWORD}"}
        risk_path = "/".join(risk.getPhysicalPath()[1:])
        url = f"{self.app.absolute_url()}/++skin++OiRA/{risk_path}/@@quaive-store-gallery-image"
        source_uid = "a" * 32
        image_data = make_image("red")
        files = [("image", "gallery.png", image_data)]

        # Keep the same authenticated user while varying the form token.
        for fields in ({}, {"_authenticator": "invalid"}):
            response = browser.testapp.post(
                url,
                params={"source_uid": source_uid, **fields},
                headers=headers,
                upload_files=files,
                status=403,
            )

            self.assertEqual(response.json, {"error": "invalid_authenticator"})
            self.assertFalse(risk.related_images)

        # Fetch the token as the Creator app does before uploading an image.
        token = browser.testapp.get(
            f"{self.portal.absolute_url()}/@@authenticator/token", headers=headers
        ).text
        browser.testapp.post(
            url,
            params={"source_uid": source_uid, "_authenticator": token},
            headers=headers,
            upload_files=files,
            status=204,
        )

        (entry,) = risk.related_images
        self.assertEqual(entry.source_uid, source_uid)
        self.assertEqual(entry.image.data, image_data)

        # A replacement returns the thumbnail fragment for the existing row.
        replacement_image_data = make_image("blue")
        response = browser.testapp.post(
            url,
            params={
                "source_uid": "b" * 32,
                "gallery_uid": entry.uid,
                "_authenticator": token,
            },
            headers=headers,
            upload_files=[("image", "gallery.png", replacement_image_data)],
            status=200,
        )

        self.assertTrue(
            html.fromstring(response.text).xpath(
                "descendant-or-self::div[@id=$id]/img",
                id=f"gallery-image-preview-{entry.uid}",
            )
        )
        self.assertEqual(risk.related_images[0].image.data, replacement_image_data)

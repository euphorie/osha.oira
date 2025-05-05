from euphorie.content import MessageFactory as _
from plone.autoform import directives
from plone.autoform.interfaces import IFormFieldProvider
from plone.namedfile.field import NamedBlobImage as NamedBlobImageField
from plone.namedfile.file import NamedBlobImage
from plone.supermodel import model
from typing import Any
from uuid import uuid4
from z3c.form.interfaces import IEditForm
from z3c.form.object import registerFactoryAdapter
from zope import schema
from zope.interface import Attribute
from zope.interface import implementer
from zope.interface import Interface
from zope.interface import provider
from zope.schema.interfaces import IList


class IImageWithCaption(Interface):
    """Describe the fields of a gallery entry stored on an OiRA risk."""

    uid = Attribute("Stable OiRA identifier for this gallery entry.")

    image = NamedBlobImageField(title=_("Image"), required=False)

    # The Image Bank upload sets this value. Form edits treat it as read-only.
    source_uid = schema.ASCIILine(
        title=_("Original Image Bank image UID"),
        required=False,
        readonly=True,
    )

    caption = schema.Text(
        title=_("Image caption"),
        description=_("Write a caption for this image. (Optional)"),
        required=False,
    )


@implementer(IImageWithCaption)
class ImageWithCaption:
    """Store an OiRA gallery entry and its optional Image Bank source.

    The entry UID identifies its download URL and its row in the edit form.
    It survives reordering and replacement. The source UID identifies the
    original image in Quaive and is cleared when a user replaces it in OiRA.
    """

    def __init__(
        self,
        image: NamedBlobImage | None = None,
        source_uid: str | None = None,
        caption: str | None = None,
    ) -> None:
        self.uid: str = uuid4().hex
        self.caption = caption
        self.image = image
        self.source_uid = source_uid

    @property
    def image_copy_url(self) -> str | None:
        """Return the stored image's download path relative to the risk."""
        if self.image:
            return f"@@gallery-image/{self.uid}"
        return None

    @property
    def image_preview_url(self) -> str | None:
        """Version the download path so an open form reloads a replaced image."""
        if self.image:
            return f"{self.image_copy_url}?v={self.image.modified}"
        return None


registerFactoryAdapter(IImageWithCaption, ImageWithCaption)


class IRelatedImagesField(IList):
    """Identify gallery lists for widget and REST serializer lookup."""


@implementer(IRelatedImagesField)
class RelatedImagesField(schema.List):
    """Store a list whose items use the captioned image schema."""

    def __init__(self, **kwargs: Any) -> None:
        if "value_type" in kwargs:
            raise ValueError("value_type must not be set")

        super().__init__(
            value_type=schema.Object(
                schema=IImageWithCaption, title=_("Related image with caption")
            ),
            **kwargs,
        )


@provider(IFormFieldProvider)
class IRelatedImagesBehavior(model.Schema):
    """Add the captioned image gallery to the risk's Information fieldset."""

    related_images = RelatedImagesField(
        title=_("Link images from the Image bank."),
        required=False,
    )
    model.fieldset(
        "information",
        label=_("Information"),
        fields=["related_images"],
    )

    # The gallery belongs to the edit form once the risk has been created.
    directives.omitted("related_images")
    directives.no_omit(IEditForm, "related_images")

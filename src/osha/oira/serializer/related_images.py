from osha.oira.behaviors.related_images import ImageWithCaption
from osha.oira.behaviors.related_images import IRelatedImagesField
from plone.dexterity.interfaces import IDexterityContent
from plone.restapi.interfaces import IFieldSerializer
from plone.restapi.serializer.converters import json_compatible
from plone.restapi.serializer.dxfields import DefaultFieldSerializer
from typing import TypedDict
from zope.component import adapter
from zope.interface import implementer
from zope.interface import Interface

SerializedGalleryImage = TypedDict(
    "SerializedGalleryImage",
    {"download": str, "filename": str | None, "content-type": str, "size": int},
)


class SerializedGalleryEntry(TypedDict):
    """Download metadata and caption for one gallery row in the risk API."""

    image: SerializedGalleryImage | None
    caption: str | None


@adapter(IRelatedImagesField, IDexterityContent, Interface)
@implementer(IFieldSerializer)
class RelatedImagesFieldSerializer(DefaultFieldSerializer):
    """This is needed to serialize the related images field with plone.restapi."""

    def _serialize_entry(self, entry: ImageWithCaption) -> SerializedGalleryEntry:
        """Point clients to the risk's download view for the stored image."""
        image = entry.image
        copy_url = entry.image_copy_url
        if copy_url:
            image = {
                "download": f"{self.context.absolute_url()}/{copy_url}",
                "filename": image.filename,
                "content-type": image.contentType,
                "size": image.getSize(),
            }

        return {
            "image": json_compatible(image),
            "caption": json_compatible(entry.caption),
        }

    def __call__(self) -> list[SerializedGalleryEntry]:
        """Serialize the gallery in its stored order for Plone's REST API."""
        entries: list[ImageWithCaption] = self.get_value() or []
        return json_compatible([self._serialize_entry(entry) for entry in entries])

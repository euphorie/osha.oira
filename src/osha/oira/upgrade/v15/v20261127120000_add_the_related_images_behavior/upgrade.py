from collective.ftw.upgrade import UpgradeStep


class AddTheRelatedImagesBehavior(UpgradeStep):
    """Enable the gallery behavior on the risk type."""

    def __call__(self) -> None:
        self.install_upgrade_profile()

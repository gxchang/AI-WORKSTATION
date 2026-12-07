
from .core import app
from . import routes
from assets_api import register_assets
from longvideo_api import register_longvideo
from core.update_addon import register_update

register_assets(app)
register_longvideo(app)
register_update(app)

__all__ = ["app"]

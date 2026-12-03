"""Unified index of all AHub API routers."""

from ahub.routers.builtin_agents_api import (
    _INSTALL_PROGRESS,
    create_builtin_agents_router,
    onboard_builtin_entry,
)
from ahub.routers.chat_mobile_api import create_chat_mobile_router
from ahub.routers.static_and_proxy_api import (
    create_static_and_proxy_router,
    mount_frontend_static_dirs,
    resolve_upload_path,
)
from ahub.routers.user_settings_api import (
    AIHeartbeatSettingSchema,
    FavoriteContactSettingSchema,
    create_user_settings_router,
)
from ahub.agent_credentials_api import create_router as create_agent_credentials_router
from ahub.agent_delete_api import create_router as create_agent_delete_router
from ahub.agent_mail_api import create_router as create_agent_mail_router
from ahub.agent_profile_api import create_router as create_agent_profile_router
from ahub.avatar_api import create_router as create_avatar_router
from ahub.blackboard_api import create_router as create_blackboard_router
from ahub.favorites_api import create_router as create_favorites_router
from ahub.friends_api import create_friends_router
from ahub.harness_community_sources_api import create_router as create_harness_community_router
from ahub.harness_profiles_api import create_router as create_harness_profiles_router
from ahub.local_agent_lifecycle_api import create_router as create_local_agent_lifecycle_router
from ahub.local_agent_registry_api import create_router as create_local_agent_registry_router
from ahub.local_api import router as local_api_router
from ahub.local_management_api import create_router as create_local_management_router
from ahub.local_mcp_registry_api import create_router as create_local_mcp_registry_router
from ahub.local_model_gateway_api import create_router as create_local_model_gateway_router
from ahub.local_tree_api import create_router as create_local_tree_router
from ahub.memo_api import create_router as create_memo_router
from ahub.miniprogram_api import router as miniprogram_api_router
from ahub.open_gateway_api import create_router as create_open_gateway_router
from ahub.pi_plugins_api import create_router as create_pi_plugins_router
from ahub.remote_agent_api import create_router as create_remote_agent_router
from ahub.room_api import create_router as create_room_router
from ahub.scheduled_tasks_api import create_scheduled_tasks_router
from ahub.seed_api import create_router as create_seed_router
from ahub.skill_creator_api import router as skill_creator_router
from ahub.system_api import router as system_api_router
from ahub.wallet_api import create_router as create_wallet_router
from ahub.web_metadata_api import router as web_metadata_api_router
from ahub.wechat_channel_api import (
    create_router as create_wechat_channel_router,
    init_wechat_channel,
)

__all__ = [
    "_INSTALL_PROGRESS",
    "AIHeartbeatSettingSchema",
    "FavoriteContactSettingSchema",
    "create_agent_credentials_router",
    "create_agent_delete_router",
    "create_agent_mail_router",
    "create_agent_profile_router",
    "create_avatar_router",
    "create_blackboard_router",
    "create_builtin_agents_router",
    "create_chat_mobile_router",
    "create_favorites_router",
    "create_friends_router",
    "create_harness_community_router",
    "create_harness_profiles_router",
    "create_local_agent_lifecycle_router",
    "create_local_agent_registry_router",
    "create_local_management_router",
    "create_local_mcp_registry_router",
    "create_local_model_gateway_router",
    "create_local_tree_router",
    "create_memo_router",
    "create_open_gateway_router",
    "create_pi_plugins_router",
    "create_remote_agent_router",
    "create_room_router",
    "create_scheduled_tasks_router",
    "create_seed_router",
    "create_static_and_proxy_router",
    "create_user_settings_router",
    "create_wallet_router",
    "create_wechat_channel_router",
    "init_wechat_channel",
    "local_api_router",
    "miniprogram_api_router",
    "mount_frontend_static_dirs",
    "onboard_builtin_entry",
    "resolve_upload_path",
    "skill_creator_router",
    "system_api_router",
    "web_metadata_api_router",
]

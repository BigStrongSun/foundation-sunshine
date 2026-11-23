#pragma once

#include <string>

namespace sunshine {

/**
 * Absolute path of the Sunshine assets directory.
 *
 * Resolved once, in this order:
 *   1. $SUNSHINE_ASSETS_DIR
 *   2. <directory of this executable>/../share/sunshine
 *   3. the SUNSHINE_ASSETS_DIR value baked in at build time
 *
 * Step 2 is the important one: it binds the assets to the installation the
 * running binary actually lives in, so every host resolves its own user's path.
 * Relying on the build-time constant instead ties every deployment to whoever
 * compiled the binary, and that path lives in another user's home, where an
 * unrelated cleanup silently breaks clipboard sync, app images and the ABR
 * prompt.
 */
const std::string &assets_dir();

/// assets_dir() + suffix. Always returns a valid string.
std::string assets(const char *suffix);

}  // namespace sunshine

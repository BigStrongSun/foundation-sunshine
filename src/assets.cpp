#include "src/assets.h"

#include <cstdlib>
#include <filesystem>

#if defined(__linux__)
  #include <limits.h>
  #include <unistd.h>
#endif

namespace sunshine {
  namespace {
    std::string resolve() {
      if (const char *env = std::getenv("SUNSHINE_ASSETS_DIR"); env != nullptr && *env != '\0') {
        return std::string { env };
      }

#if defined(__linux__)
      // /proc/self/exe reports the real path even when the binary was reached
      // through a symlink, which is what we want: the assets must belong to the
      // installation that started this process, not to the machine that built it.
      char exe[PATH_MAX] {};
      const auto len = ::readlink("/proc/self/exe", exe, sizeof(exe) - 1);
      if (len > 0) {
        const std::filesystem::path candidate =
          std::filesystem::path { exe }.parent_path().parent_path() / "share" / "sunshine";
        std::error_code ec;
        if (std::filesystem::is_directory(candidate, ec) && !ec) {
          return candidate.string();
        }
      }
#endif

      return std::string { SUNSHINE_ASSETS_DIR };
    }
  }  // namespace

  const std::string &assets_dir() {
    static const std::string dir = resolve();
    return dir;
  }

  std::string assets(const char *suffix) {
    return assets_dir() + (suffix != nullptr ? suffix : "");
  }

}  // namespace sunshine

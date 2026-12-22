"""修 buildozer 选错 build-tools 版本导致打包失败的问题。

buildozer 的 _android_list_build_tools_versions() 会把仓库里的
`build-tools;38.0.0-rc2` 用 packaging.version.parse 规范化成 "38.0.0rc2"，
排序后当成最新版，再拿 "build-tools;38.0.0rc2"（少了连字符）去调
sdkmanager → Failed to find package → 打包直接挂。

这里把 rc/preview 版本从候选里过滤掉，让 buildozer 选最新的稳定版。
"""
import glob
import os
import sys

dirs = []
try:
    import buildozer
    dirs.append(os.path.dirname(buildozer.__file__))
except Exception:
    pass
for pat in (
    "/usr/lib/python3*/site-packages/buildozer",
    "/usr/local/lib/python3*/site-packages/buildozer",
    "/usr/local/lib/python3*/dist-packages/buildozer",
    "/root/.local/lib/python3*/site-packages/buildozer",
    "/root/.buildozer/venv/lib/python3*/site-packages/buildozer",
    "/home/user/.venv/lib/python3*/site-packages/buildozer",
):
    dirs += glob.glob(pat)

MARK = "# icve: skip rc build-tools"
OLD = "            build_tools_versions.append(parse(version))"
NEW = ("            if '-' in version:  " + MARK + "\n"
       "                continue\n"
       + OLD)

patched = False
for d in sorted(set(dirs)):
    p = os.path.join(d, "targets", "android.py")
    if not os.path.exists(p):
        continue
    s = open(p).read()
    if MARK in s:
        print("already patched:", p)
        patched = True
        continue
    if OLD not in s:
        print("patch point not found in:", p)
        continue
    s = s.replace(OLD, NEW, 1)
    open(p, "w").write(s)
    print("patched:", p)
    patched = True

if not patched:
    sys.exit("buildozer android.py not found; cannot patch")

[app]
title = WhatsApp Group Link Checker
package.name = wagrouplinkchecker
package.domain = org.example
source.dir = .
source.include_exts = py,kv,txt,md
source.exclude_dirs = wa_bridge,tests,.venv,__pycache__
version = 0.2.0
requirements = python3,kivy,requests,urllib3,chardet,idna,certifi
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE
android.api = 33
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 1

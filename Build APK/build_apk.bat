@echo off
chcp 65001 >nul
title Build Android APK with Buildozer (via WSL)

set "PROJECT_DIR=%~dp0"
set "APK_OUT=%PROJECT_DIR%apk_output"

if not exist "%PROJECT_DIR%main.py" (
    echo [ERROR] لم يتم العثور على main.py في نفس مجلد البات!
    pause
    exit /b 1
)

if not exist "%APK_OUT%" mkdir "%APK_OUT%"

where wsl >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] WSL غير مثبت على ويندوز.
    echo ثبت WSL و Ubuntu اولا ثم اعد تشغيل هذا الملف.
    pause
    exit /b 1
)

for /f "delims=" %%I in ('wsl wslpath -u "%PROJECT_DIR%"') do set "WSL_SRC=%%I"
for /f "delims=" %%I in ('wsl wslpath -u "%APK_OUT%"') do set "WSL_OUT=%%I"

echo [1/3] تجهيز مجلد البناء داخل WSL...
wsl bash -lc "mkdir -p ~/android_checker_build && cp -f '%WSL_SRC%/main.py' ~/android_checker_build/main.py && cd ~/android_checker_build && if [ ! -f buildozer.spec ]; then buildozer init; fi"

echo [2/3] ضبط اعدادات buildozer.spec للاندرويد...
wsl bash -lc "cd ~/android_checker_build && python3 -c \"
p = 'buildozer.spec'
txt = open(p, encoding='utf-8').read()
replacements = {
    'title = My Application': 'title = Cookie Checker',
    'package.name = myapp': 'package.name = cookiechecker',
    'package.domain = org.test': 'package.domain = org.gawhara',
    'source.include_exts = py,png,jpg,kv,atlas': 'source.include_exts = py,png,jpg,kv,atlas,json,txt',
    'requirements = python3,kivy': 'requirements = python3,kivy,requests,urllib3,certifi,charset-normalizer,idna',
    '#android.permissions = INTERNET': 'android.permissions = INTERNET,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE',
}
for old, new in replacements.items():
    txt = txt.replace(old, new)
open(p, 'w', encoding='utf-8').write(txt)
\""

echo [3/3] بناء ملف APK...
wsl bash -lc "cd ~/android_checker_build && buildozer -v android debug && cp -f bin/*.apk '%WSL_OUT%/'"

echo.
echo [DONE] لو البناء نجح، هتلاقي ملف الـ APK جوه المجلد:
echo %APK_OUT%
pause
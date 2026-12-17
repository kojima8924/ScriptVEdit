@echo off
rem Windows: the fake Blender (ASCII only). FAKE_BLENDER_PYTHON is the python to run.
"%FAKE_BLENDER_PYTHON%" "%~dp0fake_blender.py" %*
exit /b %ERRORLEVEL%

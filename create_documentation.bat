cd doc_sphinx
rmdir /Q /S _build
call make html
rmdir /Q /S ..\doc
xcopy /S /Y /I _build\html ..\doc\
cd ..
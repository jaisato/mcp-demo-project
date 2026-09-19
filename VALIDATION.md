# Validación de correcciones

El PDF conserva bloques de código, tablas y encabezados que antes se omitían.

3 pruebas; contenido PDF comprobado con pypdf.

Comando desde la raíz del proyecto (con pytest y las dependencias de desarrollo instaladas):

```bash
PYTHONPATH=. python -m pytest -q tests
```

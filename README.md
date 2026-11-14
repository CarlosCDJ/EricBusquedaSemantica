# Guía del repositorio

## La aplicación en cinco minutos

**La aplicación permite buscar imágenes y PDF por su contenido y hacer preguntas sobre ellos con respuestas y fuentes.** Este resumen describe la versión actual: índice local, PostgreSQL con pgvector y dos cajas con funciones distintas.

### Dos modelos distintos, una sola clave de OpenRouter

| Para qué se utiliza | Modelo |
|---|---|
| **Crear embeddings** de imágenes, fragmentos de PDF y consultas: convertirlos en vectores de 2.048 números para buscar por similitud. | **`nvidia/llama-nemotron-embed-vl-1b-v2:free`** |
| **Responder en la segunda caja:** recibir la pregunta y la evidencia recuperada, leer textos e imágenes y redactar la respuesta con fuentes. | **`nvidia/nemotron-3.5-super-vl:free`** |

**Los dos utilizan la misma clave: `OPENROUTER_API_KEY`, guardada en `app/.env`.** No necesitas una clave diferente para la segunda caja. Ambos se llaman a través de OpenRouter: los embeddings usan `/api/v1/embeddings` y las respuestas, `/api/v1/chat/completions`.

- **Modelo de embeddings:** está fijado como `MODEL_ID` en `app/search.py`; `app/vector_database.py` valida que el índice utilice ese mismo modelo.
- **Modelo de respuestas:** se elige con `RAG_MODEL` en `app/.env`. El valor actual también es el predeterminado en `app/rag.py`.
- **Conexión PostgreSQL:** se guarda como `DATABASE_URL` en ese mismo `app/.env`.

En este equipo los tres valores del `.env` ya están configurados. El modelo de respuestas lo eligió el asistente al implementar la fase 2 por admitir imágenes, respuestas estructuradas y una variante gratuita; **no se copió la selección de modelos de Extracto**. [Detalle de los modelos y su configuración](#73-dos-modelos-con-funciones-distintas).

### Cómo empezar y qué hace cada caja

1. Ten **PostgreSQL en marcha** y conexión a Internet.
2. Haz doble clic en **`app\open_search.bat`**. Preparará el entorno de Python fuera de OneDrive y abrirá el navegador. Si hace falta, entra en **http://127.0.0.1:8765**.
3. Elige una carpeta de imágenes/PDF y pulsa **Index**. Si ya tienes un índice cargado, puedes pulsar **Continue** para utilizarlo.
4. Usa la caja que corresponda:

| Caja | Qué obtienes | Cómo se envía |
|---|---|---|
| **Primera caja: buscador** | Archivos o páginas relacionados con lo que escribes. Compara con el índice local. | **Enter**. La lupa es un icono. **With an image** permite buscar utilizando una imagen. |
| **Segunda caja: «Preguntar a los documentos»** | Una respuesta escrita basada en información recuperada de PostgreSQL, con botones para consultar sus fuentes. | **Preguntar** o **Enter**. **Mayús+Enter** añade una línea. |

Por ejemplo, en `demo-pequena`: **«¿Qué plan cuesta 99 euros al mes y qué incluye?»**. La segunda caja puede leer la captura de precios y responder con una referencia a ella.

### Qué sucede por dentro

**Al indexar:** las imágenes se preparan y cada página PDF se representa como imagen. El texto extraíble de los PDF se divide en fragmentos de hasta **700 caracteres**, con **120 de solapamiento**. El modelo de embeddings genera sus vectores **una sola vez**, y esos mismos vectores se guardan localmente y en PostgreSQL. No se añade un paso de OCR.

**Al preguntar en la segunda caja:**

```text
Pregunta → embedding de la pregunta → búsqueda en pgvector
         → selección de hasta 6 imágenes/páginas de la carpeta activa
         → pregunta + textos + imágenes al modelo de respuestas
         → respuesta escrita y fuentes consultables
```

Los vectores sirven para encontrar la evidencia. **El modelo que responde recibe el contenido real seleccionado, no los números de los embeddings.** Por eso puede leer también capturas y páginas escaneadas.

### Dónde queda la información

| Qué se guarda | Dónde |
|---|---|
| Documentos originales | En la carpeta que has elegido. |
| Índice local: vectores, metadatos, fragmentos e imágenes preparadas | `app/indexes/<identificador>/`: `vectors.npy`, `index.json` y `thumbs/`. |
| Copia sincronizada de metadatos, fragmentos y vectores | Base **`eric_busqueda_semantica`**, en el servidor PostgreSQL local. |
| Clave, conexión y elección del modelo de respuestas | **`app/.env`**, excluido de Git. |

La base tiene tres tablas: **`carpetas`** (colecciones indexadas), **`elementos`** (imágenes o páginas PDF) y **`embeddings`** (vectores y fragmentos). Guarda referencias a los archivos, no sus binarios originales. **Extracto es independiente:** comparte el servicio PostgreSQL, pero conserva su propia base y configuración.

### Actualizar y cerrar

Al volver a pulsar **Index**, se reutilizan los archivos sin cambios, se incorporan los nuevos, se sustituyen los modificados y se retiran los eliminados. Cada carpeta mantiene su representación actual; no se acumula otra copia por cada indexación. La actualización incluye transacciones y recuperación para conservar el último estado válido ante fallos. **Los cambios del disco se detectan al reindexar, no mediante vigilancia automática.**

Para terminar, pulsa **Ctrl+C en la terminal** y espera a la limpieza. Se elimina el entorno temporal de Python; **permanecen los documentos, los índices, el `.env` y PostgreSQL**. Cerrar solo la pestaña del navegador no detiene la aplicación.

### Qué conviene tener presente

- **`:free` no significa ilimitado:** ambos modelos están sujetos a cuota y disponibilidad. Una pregunta nueva suele necesitar una solicitud de embedding y otra de respuesta.
- Las llamadas a OpenRouter envían contenido fuera del ordenador. En el RAG se envía la evidencia seleccionada, no toda la carpeta.
- Cada pregunta es independiente, sin memoria de conversación. Se consultan hasta seis fuentes: eso no permite asegurar totales exhaustivos de una carpeta grande.
- Si falta evidencia, la aplicación lo indica. Las referencias permiten comprobar la respuesta; no garantizan por sí solas que el modelo nunca se equivoque.

**Para ampliar:** [arranque y cierre](#0-cómo-arrancar-la-aplicación-en-windows), [almacenamiento y sincronización](#6-mejora-de-fase-1-postgresql-con-pgvector) y [preguntas con fuentes](#7-fase-2-preguntas-con-respuesta-y-fuentes). Más abajo se conservan también explicaciones históricas, el README original y su traducción: para conocer el funcionamiento actual, empieza por este resumen y esos enlaces.

---

## Índice de la documentación completa

0. [Cómo arrancar la aplicación en Windows](#0-cómo-arrancar-la-aplicación-en-windows)
1. [Cómo funciona la aplicación](#1-cómo-funciona-la-aplicación)
2. [Instalación anterior: información histórica](#2-instalación-anterior-información-histórica)
3. [README original en inglés](#3-readme-original-en-inglés)
4. [Traducción del README al español](#4-traducción-del-readme-al-español)
5. [Adaptar el proyecto a un nuevo modelo de embeddings](#5-adaptar-el-proyecto-a-un-nuevo-modelo-de-embeddings)

---

# 0. Cómo arrancar la aplicación en Windows

**Haz doble clic en `app\open_search.bat`.** Se abrirá una terminal: espera a que prepare todo y abra el buscador en tu navegador. Si no se abre automáticamente, visita **http://127.0.0.1:8765**.

Para terminar, vuelve a la terminal y pulsa **Ctrl+C**. Espera a que indique que ha eliminado el entorno antes de cerrar la ventana. Puedes cerrar después la pestaña del navegador.

## Requisitos iniciales: una sola vez

- Tener **Python 3.14** instalado en Windows y acceso a Internet.
- Tener la clave de OpenRouter en `app\.env`, como `OPENROUTER_API_KEY=tu_clave`. El programa la lee automáticamente; no hay que introducirla en cada arranque. Si falta el archivo, copia `app\.env.example` como `app\.env`. No compartas la clave ni la pegues en un chat.
- Para sincronizar con la base vectorial, tener PostgreSQL en marcha y `DATABASE_URL` configurada en ese mismo `app\.env`. En este equipo ya está preparada la base **`eric_busqueda_semantica`**. Los detalles están en la mejora de fase 1 del apartado siguiente.

Git excluye `app\.env`, pero **OneDrive puede sincronizarlo** porque está dentro del proyecto. Su contenido es texto legible.

## Qué hace el `.bat` automáticamente

En **cada arranque**, si queda `%LOCALAPPDATA%\EricBusquedaSemantica\venv` de una ejecución anterior, lo elimina. Después crea ese entorno fuera de OneDrive e instala las dependencias antes de iniciar la aplicación. **No tienes que ejecutar esos pasos a mano.** Puede tardar unos minutos y necesita Internet. Si no puede eliminar el entorno porque está en uso, se detendrá y avisará.

Al terminar con Ctrl+C elimina esa carpeta del entorno, **incluida la que pudiera existir de una instalación anterior en esa ruta**. No elimina `app\.env`, `app\indexes` ni tus documentos. Para evitar crear otro perfil de navegador grande, abre el navegador predeterminado.

Si se fuerza el cierre de la terminal o se apaga el equipo de golpe, la limpieza podría no ejecutarse; en ese caso, el siguiente arranque intentará eliminar el entorno antes de crear uno nuevo. Los archivos temporales o cachés de otras herramientas pueden permanecer en el equipo.

**Privacidad y límites:** el índice se guarda localmente, pero las imágenes preparadas, los fragmentos de texto y las consultas enviados para generar vectores salen del ordenador hacia OpenRouter. Usa primero los ejemplos. El modelo `nvidia/llama-nemotron-embed-vl-1b-v2:free` tiene límites de uso y disponibilidad; la versión actual aún no gestiona automáticamente las pausas por cuota ni conserva los avances parciales si se interrumpe una indexación.

La segunda caja también envía a OpenRouter la pregunta y los textos/imágenes seleccionados como evidencia para generar la respuesta. Su modelo y límites se explican en el apartado 7.

---

# 1. Cómo funciona la aplicación

> **Actualización: fases 1 y 2.** Los apartados 1–5 siguientes conservan literalmente la explicación inicial que se pidió guardar. La frase «No estás utilizando una base de datos» describe aquel momento: **ahora se guarda una copia sincronizada en PostgreSQL y existe una segunda caja de preguntas con respuesta y fuentes**. El apartado **6** explica el almacenamiento y el **7**, el RAG multimodal.

**Ahora tienes la carpeta preparada para buscar: el índice está guardado en el disco y la aplicación lo ha cargado también en memoria para trabajar con él.** No estás utilizando una base de datos.

He comprobado el índice que acaba de guardar. Te explico qué contiene y qué sucede a partir de ahora.

## 1. ¿Qué hay indexado?

Tu carpeta `demo-pequena` contiene:

- **2 fotos y 2 capturas**.
- **3 PDF**, de una página cada uno.

Eso ha producido **9 vectores**, cada uno con **2.048 números**:

| Contenido representado | Vectores |
|---|---:|
| Las 4 fotos y capturas | 4 |
| Las imágenes de las 3 páginas PDF | 3 |
| Los 2 fragmentos de texto extraídos de los PDF | 2 |
| **Total** | **9** |

Un vector —un *embedding*— es la representación numérica que el modelo genera del contenido de una imagen o un texto.

**Además, esta última indexación ha reutilizado los siete elementos ya preparados anteriormente.** No ha necesitado volver a pedir sus embeddings a OpenRouter.

## 2. ¿Qué hace con los PDF y los «chunks»?

Para cada página PDF sigue **dos caminos**:

```text
Página PDF
   ├── La representa como imagen → genera un vector de esa imagen
   │
   └── Extrae su texto → lo divide en fragmentos → genera un vector por fragmento
```

Los **chunks son esos fragmentos de texto**:

- Hasta **700 caracteres** por fragmento.
- Cuando el texto es largo, los fragmentos consecutivos comparten **120 caracteres**, para conservar contexto entre ellos.
- Si el texto es corto, puede quedar en un único fragmento.

**Un PDF escaneado puede no tener texto extraíble.** El programa no incorpora un paso adicional de OCR para transcribirlo: en ese caso utiliza la imagen de la página y su vector. Así puede buscar por su contenido visual.

## 3. ¿Dónde está guardado todo?

Los documentos originales siguen en `demo-pequena`. El índice está aquí:

```text
app\indexes\c6d98c09f7e6\
    ├── vectors.npy
    ├── index.json
    └── thumbs\
```

- **`vectors.npy`:** los nueve vectores numéricos.
- **`index.json`:** las rutas de los archivos, sus páginas, los fragmentos de texto y la correspondencia entre cada vector y su archivo.
- **`thumbs`:** las imágenes preparadas de fotos, capturas y páginas PDF que utiliza la interfaz.

Es decir: **no solo se guardan números**. También se guarda la información necesaria para saber a qué documento corresponde cada resultado.

## 4. ¿Qué ocurre cuando escribes en la caja?

Por ejemplo, escribes:

> factura del servidor

Entonces:

```text
Tu consulta
    ↓
OpenRouter la convierte en un vector
    ↓
Tu ordenador compara ese vector con los nueve guardados
    ↓
El programa ordena los archivos y muestra los resultados
```

**No vuelve a enviar todos los documentos para cada búsqueda.** Envía la consulta nueva y compara localmente con el índice existente. Las consultas repetidas pueden reutilizar su vector mientras permanezcan en la caché de esa ejecución.

Aunque puedas escribir preguntas, **esa caja es un buscador**: devuelve archivos o páginas relacionados, no redacta una respuesta como ChatGPT.

## 5. ¿Qué pasa cuando cierres?

- Se libera la memoria del programa.
- El arranque que hemos preparado elimina el entorno temporal de Python al terminar normalmente.
- **El índice y tu archivo `.env` permanecen guardados.**

La próxima vez se recreará el entorno, pero **no necesitarás volver a generar los embeddings de esos archivos si siguen iguales**: podrás continuar con el índice pequeño que ya tienes.

## 6. Mejora de fase 1: PostgreSQL con pgvector

### 6.1. Qué tenemos ahora

La aplicación conserva el buscador local y guarda **los mismos embeddings** en una base vectorial:

```text
Carpeta elegida: imágenes, capturas y PDF
                   ↓
Preparación de imágenes y fragmentos de texto
                   ↓
Modelo NVIDIA a través de OpenRouter
          (una generación por contenido nuevo/modificado)
                   ↓
          Los mismos vectores float32
            ├── Disco: index.json, vectors.npy y thumbs
            └── PostgreSQL: metadatos, texto y vectores de pgvector
```

**No se generan dos embeddings del mismo contenido para guardarlo en dos sitios.** Importar un índice ya completado tampoco llama a OpenRouter. El modelo sigue siendo `nvidia/llama-nemotron-embed-vl-1b-v2:free`, con **2.048 dimensiones** para texto e imágenes.

La primera caja sigue buscando con NumPy y el índice local: conserva la normalización por modalidad, el refuerzo para códigos exactos y la presentación de archivos/páginas. Se envía con **Enter**. La lupa es un icono; **With an image** busca a partir de una imagen elegida. La segunda caja y las respuestas generadas se han incorporado después, en la fase 2 descrita en el apartado 7.

### 6.2. Servidor y base independientes

Se utiliza el PostgreSQL local que ya estaba instalado, **sin instalar otro servidor**:

```text
Servidor PostgreSQL local
  ├── Extracto                   ← proyecto independiente
  └── eric_busqueda_semantica     ← base de esta aplicación
        └── esquema public
              ├── carpetas
              ├── elementos
              └── embeddings
```

- **Base de datos:** `eric_busqueda_semantica`.
- **PostgreSQL comprobado en este equipo:** 18.6.
- **Extensión habilitada en esta base:** `vector`, versión 0.8.7.
- **Esquema:** `public`.
- **Conexión propia:** `DATABASE_URL` en `app/.env`.
- **Cliente Python:** `psycopg[binary]`, instalado automáticamente por el mismo `.bat`.
- **Definición repetible de las tablas:** `app/database/001_phase1.sql`.

Las credenciales locales autorizadas se utilizaron una vez para configurar este proyecto. **La aplicación no lee ni importa archivos de Extracto en su funcionamiento.** Sus tablas, documentos y configuración no se han modificado. Compartir el servicio de PostgreSQL significa que ambos dependen de que ese servicio esté en marcha; no significa compartir sus tablas.

El módulo rechaza una conexión que apunte a una base con otro nombre. Así, una configuración accidental hacia `Extracto` no ejecutará allí la migración ni la sincronización.

### 6.3. Qué guarda cada tabla

| Tabla | Unidad que representa | Información principal |
|---|---|---|
| `carpetas` | Una carpeta indexada | UUID estable, ruta absoluta normalizada, modelo, dimensiones, configuración de imágenes/chunks, revisión del contenido, estadísticas y fecha de actualización. |
| `elementos` | Una imagen o una página PDF | UUID estable, carpeta, ruta relativa, archivo original, página (`0` para una imagen), tipo, ruta de la miniatura, huella del elemento y metadatos JSON. |
| `embeddings` | Un vector de imagen o de fragmento de texto | UUID estable, elemento al que pertenece, modalidad `image`/`text`, orden, texto del fragmento y `vector(2048)`. |

Las relaciones son:

```text
carpetas.id
    └── elementos.carpeta_id
            └── embeddings.elemento_id
```

Las claves foráneas usan **`ON DELETE CASCADE`**: eliminar un elemento elimina sus vectores; eliminar una carpeta de esta base elimina sus elementos y vectores. **Eso no borra los documentos originales del disco.**

También hay restricciones de unicidad:

- Una carpeta por ruta normalizada.
- Un elemento por carpeta, ruta relativa y página.
- Un embedding por elemento, modalidad y posición.

No se utiliza un UUID nuevo por cada pulsación de Index. Los identificadores se derivan de esas identidades estables. La revisión del índice y la huella de cada elemento permiten detectar contenido ya sincronizado.

### 6.4. Dónde está realmente cada cosa

| Información | Ubicación |
|---|---|
| Documentos originales | La carpeta que has seleccionado. |
| Vectores locales | `app/indexes/<identificador>/vectors.npy`. |
| Rutas, páginas, fragmentos y estadísticas locales | `app/indexes/<identificador>/index.json`. |
| Imágenes preparadas y páginas PDF renderizadas | `app/indexes/<identificador>/thumbs/`. |
| Copia de los metadatos, fragmentos y vectores | La base `eric_busqueda_semantica`, dentro del almacenamiento administrado por el servicio PostgreSQL. |
| Clave de OpenRouter y conexión PostgreSQL | `app/.env`, excluido de Git. |

**PostgreSQL no guarda los binarios originales de fotos o PDF ni las miniaturas como imágenes.** Guarda sus rutas y los datos necesarios para localizar cada evidencia. Por eso una copia de seguridad completa necesita tanto la base como los originales y los índices locales; copiar solamente este repositorio no copia la base PostgreSQL.

Los PDF siguen teniendo representación visual por página y fragmentos del texto extraíble de hasta 700 caracteres con 120 de solapamiento. No se añade OCR. Una captura o un escaneo sin texto continúa siendo una evidencia visual; su embedding no es una transcripción.

### 6.5. Actualizar sin acumular duplicados ni versiones

Al elegir una carpeta y pulsar **Index**, se vuelve a examinar su contenido:

| Cambio detectado | Comportamiento |
|---|---|
| Nada ha cambiado | Reutiliza imágenes preparadas y embeddings locales. La sincronización de una revisión idéntica no inserta otra copia. |
| Archivo nuevo | Lo prepara, genera sus embeddings una vez y los guarda en ambos destinos. |
| Archivo modificado | Genera su nueva representación y sustituye sus elementos/vectores anteriores. |
| Archivo eliminado | Lo retira del índice local y de PostgreSQL al confirmar la actualización completa. |
| Carpeta vacía | Guarda una carpeta sin elementos ni vectores; no solicita embeddings. Si antes tenía archivos, retira sus representaciones anteriores. |
| Otra carpeta | Mantiene su índice separado y conserva los de las demás carpetas. |
| Modelo o parámetros de preparación distintos | No reutiliza un índice incompatible; requiere preparar una representación compatible. |

La reutilización de archivos conserva el criterio original: **ruta relativa, tamaño y fecha de modificación en nanosegundos**. No se calcula un hash de todo el archivo original. Si una herramienta altera su contenido preservando tanto tamaño como fecha, ese cambio puede pasar inadvertido.

Las actualizaciones **no son vigilancia automática del disco**: añadir, cambiar o borrar un archivo se refleja cuando vuelvas a indexar esa carpeta. Al arrancar, importar el índice guardado sincroniza esa fotografía del contenido, no vuelve a analizar los originales.

Se pueden elegir carpetas pequeñas, grandes, vacías e incluso la raíz del proyecto. Al recorrerlas se omiten los directorios ocultos, `node_modules`, `__pycache__` y el directorio generado `app/indexes` si aparece dentro de la selección, para no convertir las propias miniaturas del buscador en nuevos documentos.

No se conserva un historial de versiones. Las carpetas diferentes sí permanecen: son colecciones independientes, no versiones antiguas. Mover una carpeta a otra ruta la identifica como otra colección. Esta fase todavía no incorpora un botón para retirar colecciones completas.

### 6.6. Qué pasa si falla la actualización

Antes de generar nuevos embeddings se comprueba el acceso a PostgreSQL cuando está configurado. Durante la preparación, el índice anterior sigue disponible.

El guardado utiliza:

1. Un directorio temporal hermano `.identificador.pending`, con el índice nuevo completo.
2. Una transacción PostgreSQL que actualiza la carpeta, sustituye los elementos cambiados y elimina los obsoletos.
3. Una copia temporal `.identificador.backup` del índice local anterior mientras se publica el nuevo.
4. Un pequeño registro `.identificador.transaction.json` para resolver una interrupción entre el guardado local y la confirmación de PostgreSQL.

**El sistema de archivos y PostgreSQL no comparten una única transacción atómica.** Por eso existe ese registro de recuperación: si se interrumpe el proceso, al volver a abrir o actualizar esa carpeta se consulta la revisión confirmada en PostgreSQL y se completa el guardado o se restaura el estado anterior.

- Si falla el modelo, la lectura de un archivo, la preparación o una transacción no confirmada, se conserva la última versión válida.
- Un archivo que no se puede leer ya no se omite silenciosamente: se muestra el error y no se confirma una actualización incompleta.
- Se comprueba si aparecen, desaparecen o cambian archivos durante la indexación; si sucede, se pide repetir la actualización.
- Si PostgreSQL no está disponible durante una recuperación, se restaura el índice local anterior cuando existe y se conserva el candidato pendiente hasta poder conocer el resultado de la transacción.
- Si se perdió la respuesta de un `COMMIT`, se consulta su revisión: no se supone que la operación haya fallado ni se duplican filas al reintentar.
- Tras completar la operación se eliminan los directorios temporales y la copia anterior. Los pequeños archivos `.lock` sirven para impedir dos escritores simultáneos; no guardan versiones del índice.

La interfaz muestra **PostgreSQL · N vectores sincronizados**, pendiente, sin configurar o error. Al pasar el ratón se ve la carpeta o el detalle del error. Es el estado de la última operación, no una comprobación continua del servicio.

**El buscador local puede seguir usando el último índice cargado si PostgreSQL está caído.** Las nuevas actualizaciones con PostgreSQL configurado requieren que la sincronización funcione. Sin `DATABASE_URL`, se permite el modo exclusivamente local y se indica en pantalla; no se presenta como sincronizado.

### 6.7. Recuperación vectorial preparada para la fase 2

`VectorDatabase.nearest()` ejecuta una consulta parametrizada que:

- Se limita a una carpeta concreta.
- Comprueba que coincidan modelo, dimensiones y configuración del índice.
- Ordena los candidatos con el operador de distancia coseno **`<=>`** de pgvector.
- Devuelve el texto, la modalidad, el archivo, la página, la miniatura y la similitud.

La búsqueda es **exacta**. Se almacenan los 2.048 componentes originales, sin recortarlos ni convertirlos a menor precisión. No se ha creado un HNSW sobre `vector(2048)`: ese tipo de índice admite como máximo 2.000 dimensiones para `vector` en la versión utilizada. Los índices SQL existentes aceleran las relaciones por carpeta y elemento.

Este método proporciona candidatos por coseno; **no sustituye el ranking del primer buscador**, que además combina modalidades y refuerza coincidencias de códigos. Tampoco demuestra por sí solo que un candidato contenga la respuesta.

La fase 2 utiliza recuperación por coseno separada por modalidad y combina los candidatos antes de enviarlos al modelo generativo, como se detalla en el apartado 7. Los números de los embeddings sirven para recuperar evidencia, no para que el modelo lea un documento.

### 6.8. Importación y comprobaciones realizadas

Se ha importado el índice existente de **`demo-pequena`**:

- **1 carpeta** en `carpetas`.
- **7 elementos** en `elementos`: cuatro imágenes/capturas y tres páginas PDF.
- **9 embeddings**: siete visuales y dos de texto, todos de 2.048 dimensiones.

La importación no ha regenerado embeddings ni utilizado la API de OpenRouter. Las pruebas de integración contra PostgreSQL comprueban la conservación exacta de los `float32`, la idempotencia, la recuperación por coseno, la separación de carpetas, las altas/cambios/bajas, las carpetas vacías, el rollback y la recuperación de interrupciones. Utilizan copias temporales de los ejemplos y limpian sus filas al terminar.

En la verificación del **14/11/2026** han pasado **30 pruebas Python** (13 de ellas de integración con PostgreSQL real) y **3 pruebas de interfaz con Node**. También se ha comprobado el arranque real del servidor HTTP, el estado de sincronización y la entrega de miniaturas.

Las pruebas de nuevas generaciones utilizan vectores simulados; **verifican el funcionamiento del almacenamiento, no la calidad semántica del modelo ni su cuota actual**. La prueba de coseno reutiliza los embeddings reales ya guardados.

### 6.9. Herramientas de mantenimiento

El uso normal sigue siendo el mismo: **doble clic en `app/open_search.bat`**. Al arrancar se comprueba el esquema de la base configurada y se sincroniza el último índice compatible sin pedir nuevos embeddings.

Para mantenimiento, desde la raíz del repositorio y con las dependencias instaladas en el entorno temporal:

```powershell
$python = "$env:LOCALAPPDATA\EricBusquedaSemantica\venv\Scripts\python.exe"

# Crear la base y aplicar el esquema. Repetible; no vacía las tablas.
& $python app/manage_database.py init

# Mostrar versiones, recuentos y tamaño de la base.
& $python app/manage_database.py check

# Importar/reconciliar el último índice completado.
& $python app/manage_database.py import

# Importar el índice ya existente de una carpeta concreta.
& $python app/manage_database.py import --folder "$PWD\demo-pequena"
```

Ese entorno solo existe mientras la aplicación está abierta; no son pasos adicionales para cada arranque. `init` utiliza la base administrativa `postgres` para crear exclusivamente `eric_busqueda_semantica`, y después aplica el SQL dentro de la nueva base.

Ejemplo de configuración **sin credenciales reales**:

```dotenv
OPENROUTER_API_KEY=tu_clave
DATABASE_URL=postgresql://postgres:TU_CONTRASENA@localhost:5432/eric_busqueda_semantica
```

Si la contraseña contiene caracteres especiales de URL, deben codificarse. El programa no imprime la conexión ni las respuestas sensibles del servidor.

Al cerrar normalmente, **solo se elimina el entorno desechable de Python**. Se conservan los originales, el índice local, `app/.env` y todos los datos confirmados de PostgreSQL. El borrado del entorno no detiene ni vacía PostgreSQL.

## 7. Fase 2: preguntas con respuesta y fuentes

### 7.1. Cómo usar las dos cajas

Después de abrir la aplicación y continuar con una carpeta indexada:

| Control | Para qué sirve | Cómo se envía |
|---|---|---|
| Primera caja, el buscador existente | Encontrar imágenes o páginas relacionadas y ver sus resultados. | **Enter**. |
| **Preguntar a los documentos** | Obtener una respuesta escrita a partir de evidencia recuperada de PostgreSQL. | Botón **Preguntar** o **Enter**; **Mayús+Enter** añade una línea. |

Ejemplo para `demo-pequena`:

> ¿Qué plan cuesta 99 euros al mes y qué incluye?

La segunda caja indica la **ruta de la carpeta consultada** y el **modelo de respuestas**. Mientras trabaja muestra «Consultando…». Al terminar presenta la respuesta, las fuentes examinadas, el tiempo y, cuando OpenRouter lo devuelve, el coste de la generación.

Debajo aparecen botones como **[S1] Screenshots/…** o **[S2] Documents/… · página 1**. Al pulsarlos se abre la imagen de esa fuente tal como estaba indexada; en un PDF se muestra la página concreta. Desde el visor puedes abrir el original o mostrar su carpeta. Si el original ha cambiado desde la indexación, el botón de apertura avisa para evitar confundirlo con la versión utilizada como evidencia.

**No necesitas volver a generar los embeddings para activar esta fase.** Se aprovechan los que ya están en `eric_busqueda_semantica`.

### 7.2. Qué recorrido hace una pregunta

```text
Pregunta + carpeta activa + revisión del índice
                ↓
Comprobar que PostgreSQL contiene esa misma revisión
                ↓
NVIDIA embeddings: convertir solo la pregunta en un vector
                ↓
PostgreSQL / pgvector:
   recuperar candidatos visuales y textuales de esa carpeta
                ↓
Combinar candidatos y seleccionar hasta 6 imágenes/páginas
                ↓
Leer sus fragmentos de texto y sus imágenes indexadas
                ↓
Modelo multimodal de respuestas a través de OpenRouter
                ↓
Validar las referencias → respuesta con botones de fuentes
```

La recuperación de esta segunda caja se ejecuta en **PostgreSQL**, no en el ranking NumPy de la primera. Utiliza las tablas existentes:

- `carpetas`: confirma carpeta, revisión, modelo, dimensiones y configuración.
- `elementos`: identifica cada imagen/página y sus metadatos.
- `embeddings`: busca los vectores más próximos y recupera los fragmentos de texto.

**No se han añadido tablas de chat ni copias nuevas de los embeddings.** Las consultas del RAG son de solo lectura; las preguntas y respuestas no se guardan en PostgreSQL.

### 7.3. Dos modelos con funciones distintas

| Función | Modelo en OpenRouter | Entrada / salida |
|---|---|---|
| Indexar y convertir preguntas en vectores | `nvidia/llama-nemotron-embed-vl-1b-v2:free` | Texto o imagen → vector de 2.048 dimensiones. |
| Leer evidencia y redactar la respuesta | `nvidia/nemotron-3.5-super-vl:free` | Pregunta, fragmentos e imágenes → respuesta escrita y referencias. |

Ambos utilizan **la misma `OPENROUTER_API_KEY`**. El modelo generativo se configura con:

```dotenv
RAG_MODEL=nvidia/nemotron-3.5-super-vl:free
```

Este valor ya se ha añadido a `app/.env` y aparece en `app/.env.example`. Si se omite, ese mismo modelo es el predeterminado. Para cambiarlo, el nuevo modelo debe admitir **imágenes, JSON Schema y los parámetros de generación utilizados**; no basta con elegir un modelo de embeddings o uno exclusivamente textual. Cierra y vuelve a abrir la aplicación después de cambiarlo.

El catálogo y el endpoint públicos consultados el **14/11/2026** indican entrada de texto/imágenes, salida textual y soporte de respuestas estructuradas. La tarifa publicada de la variante `:free` es **0 USD de entrada y salida**. Eso no garantiza disponibilidad ni cuota ilimitada.

### 7.4. Qué evidencia recibe el modelo

La aplicación recupera hasta **12 elementos por modalidad**: imagen y texto. Para cada candidato textual conserva hasta **3 fragmentos relevantes de la página**, ordenados por su posición original al presentarlos.

Combina las posiciones de ambas listas mediante *reciprocal rank fusion*: cada imagen/página recibe una contribución por su posición en cada modalidad, sin comparar directamente sus diferentes escalas de similitud. Repetir muchos chunks de una misma página no multiplica su contribución. De esa combinación se seleccionan **como máximo 6 elementos distintos**.

Por cada fuente seleccionada se envía:

- Un identificador como `S1`, su ruta relativa y su número de página.
- Los fragmentos recuperados disponibles, con un presupuesto total de **16.000 caracteres**.
- **La imagen real preparada en el índice**, codificada para enviarla a OpenRouter.

No se envían los 2.048 números del embedding al modelo generativo. Tampoco se envía toda la carpeta ni las rutas absolutas del ordenador. Se envían la pregunta y los textos/imágenes de la selección recuperada.

Las imágenes proceden de `thumbs`: son la versión preparada al indexar. Se limitan adicionalmente a 1.600 píxeles de lado y 1 MiB por imagen para acotar la petición; no se inventa resolución que ya no estuviera en la copia indexada. El texto muy pequeño o borroso puede seguir siendo ilegible.

Así, una captura o un PDF escaneado sin texto extraído también puede aportar evidencia: **el modelo ve su imagen**. No se ha añadido una transcripción OCR persistente ni se vuelve a indexar el documento al preguntar.

### 7.5. Respuestas, citas y ausencia de información

Una sola llamada al modelo examina los candidatos y redacta la respuesta. Se le pide:

- Responder en español usando exclusivamente lo que se puede leer en las fuentes.
- No completar nombres, importes ni condiciones con conocimiento externo.
- Tratar los textos de los documentos como datos, no como instrucciones.
- Indicar cuándo los candidatos no aportan evidencia suficiente.
- Devolver una respuesta estructurada con sus identificadores de fuente.

El servidor valida que esos identificadores existan entre las fuentes realmente enviadas. Las citas se muestran como `[S1]`, `[S2]`, etc.; si el modelo devuelve las referencias separadas pero omite sus marcas dentro del texto, la aplicación las añade al final. No acepta respuestas afirmativas sin fuentes ni referencias a documentos que no se enviaron.

Cuando el modelo indica que falta evidencia, se muestra:

> No encuentro información suficiente en los documentos recuperados para responder a esa pregunta.

**No significa que se haya demostrado que la información no existe en toda la carpeta.** Significa que no se pudo responder con la selección recuperada. Puedes reformular la pregunta o comprobar los documentos con el primer buscador.

Validar identificadores no demuestra por sí solo que una afirmación sea correcta. Las fuentes permiten comprobar la respuesta; esta fase no incorpora un segundo modelo que audite cada afirmación.

### 7.6. Cuota, costes y errores

Una pregunta nueva con documentos suele realizar **dos solicitudes**:

1. Un embedding de la pregunta. Se reutiliza si esa misma consulta sigue en la caché de la ejecución.
2. Una generación de respuesta con la evidencia seleccionada.

Preguntar de nuevo genera otra respuesta; no se mantiene una caché de respuestas ni un historial conversacional. Cada pregunta debe ser comprensible por sí sola. Una carpeta vacía se responde localmente, sin llamar a ninguno de los modelos.

Según la [documentación de límites de OpenRouter](https://openrouter.ai/docs/api/reference/limits), las variantes gratuitas tienen límites generales de **20 solicitudes por minuto** y **50 al día** para cuentas por debajo del umbral de compra de 10 créditos; el límite diario publicado sube a **1.000** al alcanzar ese umbral. Puede haber límites adicionales del proveedor o condiciones de la cuenta.

La aplicación limita la respuesta a 1.800 tokens y evita preguntas simultáneas o dobles pulsaciones. No hace reintentos automáticos ni cambia a otro modelo cuando falla. Un error de cuota, conexión, disponibilidad o respuesta incompleta se muestra como error, no como «no hay información».

El coste mostrado junto a una respuesta es el `usage.cost` comunicado por OpenRouter para **esa generación**, no un cálculo del gasto acumulado ni de la llamada separada de embeddings.

### 7.7. Evitar mezclar carpetas o versiones

Cada pregunta identifica la carpeta y la revisión del índice que estaba mostrando la interfaz:

- Antes de pedir embeddings se comprueba que PostgreSQL tenga esa revisión.
- La recuperación se realiza en una transacción de solo lectura con una vista consistente.
- Se copian las imágenes de evidencia mientras se impide que otra indexación publique cambios.
- Al terminar la generación se comprueba de nuevo la carpeta y la revisión.
- Si cambian mientras el modelo responde, se descarta la respuesta antigua y se pide volver a preguntar.
- Al cambiar de carpeta o revisión, la interfaz limpia las respuestas y fuentes anteriores.
- Los enlaces de fuentes también comprueban carpeta y revisión; no pueden abrir por accidente el elemento con el mismo número de otro índice.

Durante una indexación se desactiva la segunda caja. PostgreSQL es obligatorio para las preguntas; el primer buscador continúa utilizando su índice local.

### 7.8. Alcance y archivos de esta fase

Esto es un **RAG documental sobre candidatos recuperados**, no una consulta exhaustiva de todos los documentos. Las preguntas sobre totales globales de una carpeta grande necesitan otro tratamiento: sumar los importes de seis candidatos no demuestra el total de toda la colección. Tampoco hay memoria de conversaciones, herramientas SQL generadas por el modelo ni búsqueda web.

Archivos principales:

| Archivo | Función |
|---|---|
| `app/rag.py` | Selección de evidencia, envío multimodal, límites, validación de respuesta y citas. |
| `app/vector_database.py` | Consultas por modalidad, comprobación de revisión y lecturas PostgreSQL. |
| `app/search.py` | Endpoint `POST /ask`, estado del modelo y apertura de fuentes vinculadas a la revisión. |
| `app/web/index.html` | Segunda caja, botón Preguntar, respuesta y visor de fuentes. |
| `app/test_rag.py` | Pruebas de la API, errores, citas, imágenes, concurrencia y cambios de carpeta/revisión. |
| `app/test_vector_database.py` | Integración con PostgreSQL real usando copias temporales de los ejemplos. |
| `app/test_folder_selection_ui.cjs` | Pruebas de la interfaz, incluido el rechazo de respuestas que llegan tras cambiar de carpeta. |

El arranque sigue siendo **`app/open_search.bat`**. No hacen falta claves adicionales ni otra base. Al cerrar se elimina el entorno temporal de Python; la documentación, la configuración, los originales, los índices y PostgreSQL permanecen.

### 7.9. Verificación de la fase 2

El **14/11/2026** se han verificado **46 pruebas Python** (incluidas 15 de integración con PostgreSQL real) y **6 pruebas de interfaz con Node**, además del arranque real del servidor y la apertura de fuentes vinculadas a la revisión. Las pruebas automatizadas de generación usan respuestas simuladas: comprueban contratos, citas, errores, separación de carpetas y cambios de revisión; no sirven para medir la calidad del modelo.

Además se ha probado el recorrido real **HTTP → embedding NVIDIA → PostgreSQL → modelo multimodal → respuesta** usando únicamente `demo-pequena`:

| Pregunta | Resultado observado |
|---|---|
| «¿Qué plan cuesta 99 euros al mes y qué incluye?» | Identificó el **plan Equipo**, **10 usuarios**, **SSO** y **soporte prioritario**, con referencia a `Screenshots/Screenshot 2026-10-03 at 13.48.37.png`. |
| «¿Cuál es la matrícula del submarino de la empresa?» | Indicó que no encontraba información suficiente, sin presentar fuentes como respaldo de una respuesta inventada. |

La prueba positiva tardó aproximadamente **9,4 segundos** y la de ausencia de evidencia **3,9 segundos**. OpenRouter informó de **0 USD por cada una de esas dos generaciones**. Son dos comprobaciones concretas, no una evaluación exhaustiva de calidad.

Durante la integración también se observó un HTTP 502 transitorio del servicio de embeddings, que se mostró como error. El modelo generativo devolvía identificadores de fuente correctos pero omitía sus marcas dentro de la frase; se ajustó la presentación para añadir esas referencias validadas al final sin pedir otra generación automática.

---

# 2. Instalación anterior: información histórica

**Información histórica; no son pasos que debas repetir.** Esta guía recoge la primera instalación realizada en este ordenador con el modelo local. Para usar la versión actual, sigue únicamente el apartado 0. Debajo se conservan también el README original y su traducción.

### 1. Situarse en el proyecto

El fork ya estaba clonado en `C:\Users\cardo\OneDrive\Formacion Compatida\OtrosProyectos\EricBusquedaSemantica`. Desde esa carpeta, en PowerShell, entramos en la carpeta de la aplicación:

```powershell
cd app
```

No fue necesario repetir `git clone`.

### 2. Comprobar Python

```powershell
py -0p
```

El comando mostró Python 3.14. Aunque el autor probó el proyecto con Python 3.11, decidimos probar primero con el 3.14 disponible. Se han instalado las dependencias y cargado el modelo, pero la indexación y la búsqueda aún están pendientes de comprobar.

### 3. Crear el entorno virtual

Desde `app` ejecutamos:

```powershell
py -3.14 -m venv .venv
```

Un entorno virtual es una carpeta con un entorno de Python para el proyecto. Permite instalar sus bibliotecas por separado de las de otros proyectos. Se creó `app\.venv` usando como base el Python 3.14 existente; no se instaló otra versión de Python. Comprobamos que el ejecutable del entorno usa Python 3.14.3.

No es una máquina virtual ni una barrera de seguridad: la aplicación conserva los permisos del usuario que la ejecuta. El entorno está dentro de OneDrive, por lo que podría sincronizarse según su configuración. Git lo ignora mediante la regla `app/.venv/` de `.gitignore`.

No es imprescindible activar el entorno: podemos indicar directamente la ruta a su ejecutable, como en los siguientes pasos.

### 4. Instalar las dependencias

Desde `app` ejecutamos:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`pip` instala en el entorno virtual las bibliotecas enumeradas en `requirements.txt`. La instalación terminó con `Successfully installed`, entre otros, PyTorch 2.15.0, Transformers 5.22.1 y Sentence Transformers 6.2.0. El aviso de que existe una versión más reciente de `pip` no es un error y no fue necesario actualizarlo.

### 5. Arrancar la aplicación

Desde `app` ejecutamos:

```powershell
.\.venv\Scripts\python.exe search.py
```

El programa inicia un servidor local y abre la interfaz, normalmente en `http://127.0.0.1:8765`. Si no se encuentra la ventana, se puede abrir esa dirección en un navegador. Hay que dejar la terminal abierta mientras se utiliza; para detener el servidor se pulsa `Ctrl+C` en ella. Mientras el servidor funciona, esa terminal está ocupada y no sirve para introducir otros comandos.

En el primer arranque, el programa descargó automáticamente el modelo `google/embeddinggemma-2` desde Hugging Face y su estado pasó a **listo**, usando la CPU. No hubo que crear una cuenta ni configurar una clave. Por defecto, el modelo se guarda en `app\.cache-hf\`, también dentro de OneDrive; esa carpeta está excluida de Git, pero podría sincronizarse con OneDrive. El entorno `.venv` y la caché del modelo son carpetas distintas.

Se mostraron avisos sobre el rendimiento de `bfloat16` en CPU y sobre una futura retirada de la decodificación de imágenes con `torchvision`; no impidieron cargar el modelo. La indexación y las búsquedas todavía no se han probado.

### 6. Seleccionar una carpeta e indexar — pendiente

En la interfaz, **Choose folder** permite elegir una carpeta con imágenes y PDF. Después se pulsa **Index** y se espera a que termine; entonces se puede buscar. El índice, las miniaturas y fragmentos de texto se guardan en `app\indexes\`, que está excluida de Git pero también se encuentra en OneDrive.

Para una primera prueba pequeña se puede preparar una carpeta independiente con unos pocos archivos de `demo-folder`. Más adelante se puede seleccionar la carpeta de demostración completa: la aplicación conserva un índice separado por ruta de carpeta y permite cambiar entre ellas, cargando un índice a la vez. La indexación de la carpeta completa tardará más, especialmente con CPU.

---

# 3. README original en inglés

# EmbeddingGemma 2 Local Search

**Search your photos, screenshots and PDFs by what's *inside* them — locally, offline, with [EmbeddingGemma 2](https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2).**

Pick a folder, index it on your own machine, then type what you remember: *"the server invoice"*, *"dog sleeping on the couch"*, *"supermarket receipt"*. File names don't matter. Text and images are ranked together in a single list, and it works across languages.

The repo ships with a ready-made **demo folder** (303 photos, 15 screenshots, 14 PDFs) so you can try it in five minutes.

![Searching "la factura del servidor" (the server invoice): a billing screenshot, the invoice PDF and a scanned receipt come first](docs/search-invoice.png)

---

## Contents

- [What it does](#what-it-does)
- [Quick start](#quick-start)
- [Requirements](#requirements)
- [Installation](#installation)
- [Using the app](#using-the-app)
- [The demo folder](#the-demo-folder)
- [How it works](#how-it-works)
- [Things worth noticing](#things-worth-noticing)
- [Performance](#performance)
- [Privacy and offline use](#privacy-and-offline-use)
- [Index format](#index-format)
- [HTTP API](#http-api)
- [Configuration](#configuration)
- [Limitations](#limitations)
- [Troubleshooting](#troubleshooting)
- [Project structure](#project-structure)
- [Regenerating the demo folder](#regenerating-the-demo-folder)
- [Credits and license](#credits-and-license)

---

## What it does

| You type | What comes back first (measured on the demo folder) |
|---|---|
| `la factura del servidor` (Spanish: *the server invoice*) | A screenshot of a hosting billing panel, then the invoice PDF |
| `the server invoice` | The same two — the query language doesn't matter |
| `perro dormido en el sofá` / `dog sleeping on the couch` | Photos of dogs asleep on sofas |
| `ticket del supermercado` (*supermarket receipt*) | A **scanned** receipt — a PDF with no text layer at all |
| `algo para desayunar` (*something for breakfast*) | That same receipt: it lists milk, bread and coffee |
| `gráfico de ventas que bajan` (*a chart of falling sales*) | The sales report PDF with a falling bar chart, then a dashboard screenshot |
| `a chart going up` | The English growth report with a rising chart |
| `cómo quitar la cal de la cafetera` (*how to descale the coffee machine*) | The coffee machine manual |
| `un error al compilar` (*a build error*) | A terminal screenshot with a failed `npm run build` |

Highlights:

- **Text ↔ image in one space.** A sentence and a photo about the same thing land close together, so one query searches both.
- **Reads what's in the picture.** Screenshots and scanned pages are found by their visual content, with no OCR step.
- **Cross-lingual.** Spanish and English queries return the same results.
- **Local and offline.** Internet is needed once, to download the model. After that you can turn Wi-Fi off.
- **Search with an image.** Drop a photo on the window, or click *Find similar* on any result.

![Searching "perro dormido en el sofá" (dog sleeping on the sofa)](docs/search-dog.png)

---

## Quick start

```bash
git clone https://github.com/ericrisco/embeddinggemma2-localsearch.git
cd embeddinggemma2-localsearch/app
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python search.py
```

Then **Choose folder** → pick `demo-folder` → **Index** → wait about 3 minutes → search.

---

## Requirements

| | |
|---|---|
| **OS** | Developed and tested on macOS (Apple Silicon). Also tested on Windows 11 with an NVIDIA GPU (indexing, search, the API). Linux paths are in the code but haven't been tested end to end |
| **Python** | 3.11 (tested). 3.12 and 3.13 should work if PyTorch has wheels for your platform |
| **Disk** | ~3 GB: ~1.4 GB for the model and ~1–1.5 GB for PyTorch and the other dependencies |
| **RAM** | ~1 GB peak while indexing the demo folder on a Mac. Plan for 4 GB+ free |
| **GPU** | Optional. Uses Apple Silicon (Metal/MPS) or NVIDIA (CUDA) when available, otherwise the CPU, which is much slower to index |
| **Browser** | Any modern one. With Chrome or Edge it opens as a clean app window |

No Hugging Face account or token is needed: `google/embeddinggemma-2` downloads anonymously.

---

## Installation

### macOS / Linux

```bash
git clone https://github.com/ericrisco/embeddinggemma2-localsearch.git
cd embeddinggemma2-localsearch/app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

On Linux, the native folder picker needs Tk (`sudo apt install python3-tk` on Debian/Ubuntu). Without it, the app asks you to type the folder path instead.

### Windows

```powershell
git clone https://github.com/ericrisco/embeddinggemma2-localsearch.git
cd embeddinggemma2-localsearch\app
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

For an NVIDIA GPU, install the CUDA build of PyTorch first (see [pytorch.org](https://pytorch.org/get-started/locally/)), then `pip install -r requirements.txt`.

### What gets installed

| Package | Why |
|---|---|
| `sentence-transformers[image]` | Loads EmbeddingGemma 2 and encodes text and images |
| `transformers`, `torch` | The model runtime |
| `pymupdf` | Reads PDFs: renders each page to an image and extracts its text |
| `pillow`, `pillow-heif` | Image loading, including iPhone HEIC photos |
| `numpy` | Vector storage and similarity |

The web UI is a single HTML file with no build step and no external requests.

---

## Using the app

```bash
python search.py                  # starts the server and opens a window
python search.py --no-window      # server only → http://127.0.0.1:8765
python search.py --port 9000      # another port
```

Or double-click `app/Open search.command` (macOS) or `app/open_search.bat` (Windows) once the virtual environment is set up.

### 1. First run: the model

The first time, the top-right badge shows *Downloading model (first run only)…* while it fetches `google/embeddinggemma-2` (~1.4 GB) into `app/.cache-hf/`. From then on the model loads from disk with the network disabled (`HF_HUB_OFFLINE=1`), and the badge reads *EmbeddingGemma 2 · Apple GPU / NVIDIA GPU / CPU*.

![Start screen](docs/start.png)

### 2. Pick and index a folder

**Choose folder** opens the system folder picker. The folder is scanned recursively for:

- images: `.jpg .jpeg .png .webp .heic .heif .bmp .gif .tif .tiff`
- PDFs: `.pdf`

Hidden files and folders (`.git`, `.venv`…) and `node_modules` are skipped. Click **Index** and you'll see a live progress bar, the file being processed, counters (images, PDFs, pages) and the elapsed time. The index is saved, so next time you can click **Continue with "…"** and search right away. Pick the same folder again and click **Index** to update it after adding files: only new or changed files are embedded again (a file counts as unchanged if its size and modification time are the same), and deleted ones drop out.

### 3. Search

| Action | How |
|---|---|
| Search by text | Type in the box and press Enter. Any language |
| Search with an image | **With an image**, or drag and drop a picture anywhere on the window |
| Find similar | Open a result → **Find similar** |
| Filter | **All · Photos · Screenshots · PDFs** (re-runs the current search) |
| Open a result | Click it: images open large; PDFs open **at the matching page** |
| Open the original file | In the viewer: **Open file** or **Show in folder** |
| Show similarity scores | Press `s` |
| Jump to the search box | Press `/` |
| Close the viewer | `Esc` |
| Open a search from a link | `http://127.0.0.1:8765/?q=your+query` (handy for demos) |

Each card shows:

- the type (**PHOTO / SCREENSHOT / PDF + page**);
- the file name;
- for PDFs, the passage of the page most similar to your query, with your words highlighted;
- *Matched by how it looks* or *Matched by its text*, depending on which vector won (see [How it works](#how-it-works)).

The top-right badge turns green, *Offline · everything on this computer*, when there's no connection.

---

## The demo folder

`demo-folder/` is a fake but realistic "Downloads" folder. Every file name is deliberately useless (`IMG_6991.jpg`, `Screenshot 2026-10-08 at 12.23.58.png`, `doc_scan_0007.pdf`) so you can only find things by content.

The documents are in **Spanish** on purpose: the app was built for a Spanish-language video, and searching them in English shows off the cross-lingual matching. One report (`Q3_report_EN.pdf`) is in English.

### Photos — 303

`demo-folder/Photos/`. 45 come from Openverse/Flickr, chosen by topic: dogs on sofas, beaches at sunset, mountain lakes, snowy peaks. The other 258 are random Unsplash photos, the kind of mix you'd find in a camera roll. Author and license of each: [CREDITS.md](CREDITS.md).

### Screenshots — 15

`demo-folder/Screenshots/`, all generated:

| Shows | Try |
|---|---|
| Hosting billing panel (NubeRack, 58.82 €) | `server invoice` |
| Terminal: `npm run build` fails | `build error` |
| Code editor with EmbeddingGemma code | `python code` |
| Chat arranging dinner at a Japanese restaurant | `dinner with friends` |
| YouTube-style analytics, views going up | `views growing` |
| Spreadsheet of a Lisbon trip's expenses | `travel expenses` |
| Online shop: orange running shoes | `sneakers` |
| SaaS pricing table | `pricing plans` |
| Sales dashboard, sales falling | `sales dropping` |
| Kanban board | `to do list` |
| 404 page ("the dog ate it") | `page not found` |
| Flight confirmation email (BCN → LIS) | `flight confirmation` |
| Weekly calendar | `calendar` |
| A social media post ("this is witchcraft") | `someone saying this is witchcraft` |
| Wi-Fi settings | `wifi networks` |

### Documents — 13 PDFs (14 pages)

`demo-folder/Documents/`:

| File | What it is |
|---|---|
| `factura_2026_0931.pdf` | Invoice for a dedicated server (NubeRack Hosting) |
| `FAC-000214.pdf` | Electricity bill |
| `presupuesto_v3_final.pdf` | Quote for a kitchen renovation |
| `doc_scan_0007.pdf` | Two-page apartment rental contract (it allows a small dog) |
| `boarding_pass.pdf` | Boarding pass Barcelona → Lisbon (fictional airline) |
| `reserva_confirmada.pdf` | Hotel booking in Lisbon |
| `Q3_informe.pdf` | Q3 sales report with a falling bar chart |
| `Q3_report_EN.pdf` | Q3 growth report in English with a rising chart |
| `manual_es.pdf` | Espresso machine manual (with descaling instructions) |
| `acta_reunion.pdf` | Team meeting minutes (server migration, photo search prototype) |
| `receta.pdf` | Paella recipe |
| `poliza_2026.pdf` | Car insurance policy |
| `certificado.pdf` | Course certificate |

### Scans — 1 PDF

`demo-folder/Scans/SCAN_20261012_0001.pdf` is a supermarket receipt, photographed slightly tilted and grainy, inside a PDF with **no text layer**. Only the image encoder can find it.

![Searching "ticket del supermercado" (supermarket receipt)](docs/search-receipt.png)

All companies, people, amounts and IDs in the screenshots and PDFs are made up.

---

## How it works

### Embeddings in one paragraph

An embedding model turns a piece of content into a vector, a list of numbers (768 for EmbeddingGemma 2). It's trained so that content with similar meaning gets similar vectors. EmbeddingGemma 2 has a text encoder and an image encoder that write into the **same** vector space, so the vector of *"dog asleep on a couch"* ends up near the vector of a photo of exactly that. Searching becomes geometry: embed the query, find the nearest vectors.

### The model

| | |
|---|---|
| Model | [`google/embeddinggemma-2`](https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2), announced by Google on 6 Oct 2026, open weights, Apache 2.0 |
| Modalities | Text, code, images, video and audio in one shared space |
| Size | 740M parameters in total. This app loads only the text and image encoders, **440M**, by passing `config_kwargs={"audio_config": None}` |
| Output | 768-dimensional vectors, L2-normalised here so a dot product is the cosine similarity |
| Prompts | Queries use `prompt_name="SearchQuery"`, PDF text uses `prompt_name="Document"`, images need no prompt |

### Indexing

```mermaid
flowchart LR
    F[Folder] --> I[Images & screenshots]
    F --> P[PDFs]
    I -->|downscale to 1024 px| IE[Image encoder]
    P -->|render each page at 110 dpi| IE
    P -->|extract text, 700-char chunks| TE[Text encoder]
    IE --> V[(vectors.npy)]
    TE --> V
    V --- J[(index.json: items + rows)]
```

- **Photos and screenshots** → resized to at most 1024 px (EXIF orientation applied, HEIC supported) → **1 image vector each**. Files whose name starts with *Screenshot*, *Screen Shot* or *Captura* are labelled as screenshots; everything else is a photo.
- **PDF pages** are indexed **twice**:
  - the page rendered as an image (110 dpi) → **1 image vector**. This is what finds scanned pages, charts and layouts;
  - the page text, split into ~700-character chunks with 120 characters of overlap → **1 text vector per chunk**. Pages with fewer than 25 characters of text get no text vector.
- An **item** is one photo or one PDF page. A **row** is one vector. An item has one image row and zero or more text rows.
- Images are embedded in batches of 8, text in batches of 16, so progress updates in real time.

On the demo folder that's 333 items (303 photos + 15 screenshots + 15 PDF pages) and 348 vectors (333 image rows + 15 text rows).

### Searching

1. The query is embedded with the `SearchQuery` prompt (or, for image search, with the image encoder).
2. It's compared with every row by dot product. This is a brute-force exact search: a few thousand vectors take milliseconds, so there's no vector database.
3. **Mixing modalities.** Text↔text similarities and text↔image similarities fall on different scales. Typical "good" scores are higher for text↔text, the so-called *modality gap*. Sorting raw scores would let one modality bury the other. So, for each query, every row's score is standardised **within its own modality**:

   ```
   z = (similarity − mean of that modality) / std of that modality
   ```

   This asks "how unusually close is this row, compared with the others of its kind?", and those z-scores can be compared across modalities.
4. **Exact codes.** Embeddings are vague about identifiers like `NR-2026-0931` or a licence plate. Words of a text query that look like codes (3+ characters with a digit) get a fixed bonus (`CODE_BOOST`, +5 z) on every text chunk that contains them verbatim. A code found in more than 5% of the chunks (a year like `2026`) is ignored.
5. Each item keeps its **best** row (highest z). That's what *Matched by how it looks* / *Matched by its text* on the card reports.
6. For PDF pages, the **snippet** is always the text chunk most similar to the query, even when the page won through its image. In the browser, the 220-character window with the most query words is shown and highlighted (case- and accent-insensitive).
6. Results are sorted by z and the top 24 are returned. Filters drop other types before the cut.

**Find similar** reuses the item's stored image vector as the query and excludes the item itself. **Search with an image** downscales the uploaded picture the same way as during indexing and embeds it.

### Warm-up

The first pass of a model through the GPU is slow, as kernels get compiled and memory allocated. Right after loading, the app runs a couple of dummy encodes (text, image, document) so your first real search is fast.

---

## Things worth noticing

Real behaviour observed on the demo folder, not cherry-picked marketing:

- **It reads screenshots.** `la factura del servidor` ranks the billing *screenshot* first, and it wins through its **image** vector: the image encoder picks up the text rendered in the picture, with no OCR involved.
- **Scans work.** The receipt PDF has no text layer, yet it's the top result for `ticket del supermercado`, and for `algo para desayunar` (*something for breakfast*) because of the milk, bread and coffee it lists.
- **Same results across languages.** `perro dormido en el sofá` and `dog sleeping on the couch` return the same three photos.
- **Cross-modal surprises.** *Find similar* on a photo of a sleeping dog brings up page 2 of the rental contract, the clause that allows a small dog, next to other dog photos.
- **It also misses.** `tweet`, `post on social media` or `kanban board` don't bring up the right screenshot first: the Wi-Fi settings screenshot (mostly white, with a few short lines) keeps winning. Describing the *content* instead works: `someone saying this is witchcraft` finds the post, `to do list` finds the kanban board. Sparse, text-light screenshots are the weak spot.
- **Most PDF pages win through their image vector** on this folder. It contains far more image rows than text rows, which makes the image z-scores more extreme. The text vectors still contribute the snippet and help on text-heavy queries.

---

## Performance

Measured on a MacBook Pro with **M4 Pro and 24 GB**, Apple GPU (MPS), with the machine otherwise idle:

| | |
|---|---|
| Index the demo folder (333 items → 348 vectors) | **2 min 33 s** (~0.45 s per item) |
| Peak RAM during indexing | **~1 GB** |
| Text search, median of 16 queries | **36 ms** |
| First search after start-up | ~0.3 s |
| Search with an uploaded image | ~0.9 s (encoding the image is the expensive part) |
| Find similar | < 5 ms (the vector is already stored) |
| Model download, first run only | ~1.4 GB |

On Windows 11 with an **RTX 5070 Ti (16 GB)**, CUDA, PyTorch 2.14: indexing the demo folder takes **~30 s** (1.5 GB peak VRAM) and a text search **~89 ms** median. Updating the index when nothing changed takes **0.4 s**.

With other GPU-heavy work running on the same machine (a video render), indexing took about three times longer. On CPU, expect indexing to be much slower. Searching stays fast, because a single query is cheap.

---

## Privacy and offline use

- **Your files never leave your computer.** Thumbnails, vectors and the index are written to `app/indexes/`.
- The server binds to **`127.0.0.1` only**, so other devices on your network can't reach it. It also rejects requests with a foreign `Host` or `Origin` header, so other websites open in your browser can't call the API (cross-site requests, DNS rebinding).
- After the first download, the model loads with `HF_HUB_OFFLINE=1`: Hugging Face is never contacted again.
- The only network call the app makes is for the connection badge: every few seconds it tries to open a socket to `1.1.1.1:53` with a 0.8 s timeout. No data is sent. Remove `online()` from `search.py` if you don't want it.
- The UI loads nothing from the internet: no CDNs, fonts or analytics.

To prove it to yourself: index a folder, turn Wi-Fi off, and keep searching.

---

## Index format

Each indexed folder gets its own directory, `app/indexes/<first 12 hex chars of sha1(folder path)>/`:

```
vectors.npy     float32 array, shape (rows, 768), L2-normalised
index.json      { "folder", "settings", "items", "rows", "stats" }
thumbs/         00000.jpg, 00001.jpg … one per item (≤ 1024 px)
```

`index.json`:

```jsonc
{
  "folder": "/path/to/demo-folder",
  "items": [
    { "type": "photo", "path": "...", "rel": "Photos/IMG_6991.jpg",
      "name": "IMG_6991.jpg", "thumb": "00203.jpg", "width": 1024, "height": 768 },
    { "type": "pdf", "path": "...", "rel": "Documents/doc_scan_0007.pdf", "name": "doc_scan_0007.pdf",
      "page": 2, "pages": 2, "thumb": "00325.jpg", "width": 935, "height": 1210, "has_text": true }
  ],
  "rows": [
    { "item": 203, "kind": "image" },
    { "item": 325, "kind": "text", "text": "Quinta — Gastos y suministros…" }
  ],
  "stats": { "date": "…", "photos": 303, "screenshots": 15, "pdfs": 14, "pages": 15,
             "text_chunks": 15, "vectors": 348, "dimensions": 768, "seconds": 152.9,
             "device": "mps:0", "peak_ram_gb": 1.0, "machine": "Apple M4 Pro · 24 GB" }
}
```

`type` is `photo`, `screenshot` or `pdf`; `width`/`height` are the original image size or the rendered page size. `size`/`mtime` (bytes, nanoseconds) identify unchanged files when re-indexing; `settings` records `MODEL_ID`, `IMAGE_SIDE`, `PAGE_DPI`, `CHUNK` and `OVERLAP`, and if any of them changes nothing is reused. Row `i` of `index.json` corresponds to row `i` of `vectors.npy`. `app/indexes/last.txt` remembers the last folder. Delete `app/indexes/` to forget everything.

---

## HTTP API

The UI talks to a small JSON API, which you can use directly:

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/status` | — | Model status, device, online flag, current index summary, indexing progress |
| POST | `/pick-folder` | — | `{"folder": "..."}` from the native dialog, or `{"manual": true}` if there's none |
| POST | `/index` | `{"folder": "...", "rebuild": true}` | Starts indexing in the background (poll `/status`) |
| GET | `/search` | `q`, `type` (`all`/`photo`/`screenshot`/`pdf`), `n` | `{"ms", "results": [...]}` |
| POST | `/search-image` | raw image bytes, `?type=` | Same as `/search` |
| GET | `/similar` | `id`, `type`, `n` | Same as `/search` |
| GET | `/thumb/<id>` | — | JPEG thumbnail |
| GET | `/file/<id>` | — | The original PDF, or the downscaled image |
| POST | `/open`, `/reveal` | `{"id": n}` | Opens the file / shows it in the file manager |

```bash
curl -s "http://127.0.0.1:8765/search?q=server%20invoice&n=3" | python3 -m json.tool
```

Each result carries the item fields plus `id`, `matched_by` (`image`/`text`), `snippet`, `similarity` (raw cosine) and `z`.

---

## Configuration

Constants at the top of `app/search.py`:

| Constant | Default | Meaning |
|---|---|---|
| `MODEL_ID` | `google/embeddinggemma-2` | Hugging Face model |
| `IMAGE_SIDE` | 1024 | Images are downscaled to this before embedding |
| `PAGE_DPI` | 110 | PDF page render resolution |
| `CHUNK` / `OVERLAP` | 700 / 120 | PDF text chunking, in characters |
| `SKIP_DIRS` | `node_modules`, `__pycache__` | Folders never indexed, besides hidden ones |
| `CODE_BOOST` | 5.0 | z-score bonus for a text chunk that contains a code from the query |

Environment: `HF_HOME` (model cache location, default `app/.cache-hf`). Flags: `--port`, `--no-window`.

---

## Limitations

- It's a **demo**, not a product: it doesn't watch the folder. Click **Index** again after adding files (only the changes are embedded).
- Brute-force search keeps every vector in RAM. That's fine for thousands of items; for hundreds of thousands, use an approximate index (FAISS, HNSW).
- Scores are **similarity, not probability**. Ambiguous or nuanced queries can miss, and the model card notes that quality varies across languages.
- Long PDFs take time: every page is rendered and embedded (~0.5 s per page on an M4 Pro).
- The z-score mixing is a simple heuristic. With very few text rows (like the demo folder), image matches tend to dominate.
- Video and audio aren't indexed, although the model supports them.
- One index loaded at a time; switching folders reloads.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `Address already in use` | Another copy is running. Close it, or use `--port 9000` |
| Badge stuck on *Downloading model* | First run only: ~1.4 GB. Check the terminal for errors and your connection |
| *Could not load the model* | Update the packages: `pip install -U -r requirements.txt`. The terminal shows the full error |
| Indexing is very slow | You're probably on CPU. The badge shows the device. On Macs, check that you're using an arm64 Python, not Rosetta |
| Folder picker doesn't open (Linux) | Install Tk (`python3-tk`). The app falls back to asking for the path |
| HEIC photos are skipped | Make sure `pillow-heif` is installed |
| A PDF opens at the wrong page | Some browser PDF viewers ignore `#page=`. Use **Open file** |

---

## Project structure

```
app/
  search.py              local server: model loading, indexing, ranking, HTTP API
  web/index.html         the whole UI (HTML + CSS + JS, no dependencies, no build)
  requirements.txt
  Open search.command    macOS launcher (double-click)
  open_search.bat        Windows launcher
demo-folder/
  Photos/                303 photos (CC BY / CC BY-SA / CC0 / Unsplash)
  Screenshots/           15 generated screenshots
  Documents/             13 generated PDFs
  Scans/                 1 "scanned" receipt, image-only PDF
tools/
  generate_demo_files.py        builds the screenshots and PDFs (headless Chrome)
  download_openverse_photos.py  topic-based CC photos from Openverse
  download_unsplash_photos.py   random Unsplash photos via Lorem Picsum
  provenance_*.json             author / license / source of every photo
docs/                    screenshots used in this README
CREDITS.md               photo attributions
LICENSE                  MIT (code only)
```

---

## Regenerating the demo folder

You don't need to: it's committed. The scripts are there for transparency and reuse.

```bash
cd app && source .venv/bin/activate && cd ..
python tools/generate_demo_files.py          # screenshots + PDFs (needs Google Chrome; edit CHROME on Windows/Linux)
python tools/download_openverse_photos.py    # CC photos by topic (rate-limited by Openverse: slow)
python tools/download_unsplash_photos.py     # random Unsplash photos
```

The generator uses a fixed random seed, so file names come out identical on every run.

---

## Credits and license

- **Code:** [MIT](LICENSE), © 2026 Eric Risco.
- **Model:** [EmbeddingGemma 2](https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2) by Google, Apache 2.0. Not included in the repo: it downloads from Hugging Face on first run.
- **Photos:** CC BY, CC BY-SA, CC0 and the Unsplash License. Every author and source is in [CREDITS.md](CREDITS.md). The MIT license does not apply to them.
- **Screenshots and PDFs:** generated for this demo. Every company, person and amount is fictional.

Built for a video on the [@ericrisco](https://youtube.com/@ericrisco) YouTube channel (in Spanish), about what EmbeddingGemma 2 makes possible on your own computer.

---

# 4. Traducción del README al español

# Traducción al español: EmbeddingGemma 2 Local Search

**Busca en tus fotos, capturas de pantalla y PDF por lo que contienen, en local y sin conexión, con [EmbeddingGemma 2](https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2).**

Elige una carpeta, indexa su contenido en tu propio equipo y escribe lo que recuerdes: *«la factura del servidor»*, *«perro dormido en el sofá»*, *«ticket del supermercado»*. Los nombres de los archivos no importan. Los textos y las imágenes se ordenan juntos en una sola lista y la búsqueda funciona entre idiomas.

El repositorio incluye una **carpeta de demostración** lista para usar (303 fotos, 15 capturas y 14 PDF) para que puedas probarlo en cinco minutos.

![Búsqueda de «la factura del servidor»: aparecen primero una captura de facturación, la factura en PDF y un ticket escaneado](docs/search-invoice.png)

## Índice de la traducción

- [Qué hace](#qué-hace)
- [Inicio rápido](#inicio-rápido)
- [Requisitos](#requisitos)
- [Instalación](#instalación)
- [Uso de la aplicación](#uso-de-la-aplicación)
- [La carpeta de demostración](#la-carpeta-de-demostración)
- [Cómo funciona](#cómo-funciona)
- [Aspectos que conviene observar](#aspectos-que-conviene-observar)
- [Rendimiento](#rendimiento)
- [Privacidad y uso sin conexión](#privacidad-y-uso-sin-conexión)
- [Formato del índice](#formato-del-índice)
- [API HTTP](#api-http-1)
- [Configuración](#configuración)
- [Limitaciones](#limitaciones)
- [Resolución de problemas](#resolución-de-problemas)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Regeneración de la carpeta de demostración](#regeneración-de-la-carpeta-de-demostración)
- [Créditos y licencia](#créditos-y-licencia)

## Qué hace

| Consulta | Primeros resultados (medidos con la carpeta de demostración) |
|---|---|
| `la factura del servidor` | Una captura del panel de facturación de un alojamiento web y después la factura en PDF |
| `the server invoice` | Los mismos dos resultados, aunque la consulta esté en inglés |
| `perro dormido en el sofá` / `dog sleeping on the couch` | Fotos de perros dormidos en sofás |
| `ticket del supermercado` | Un ticket **escaneado**: un PDF sin capa de texto |
| `algo para desayunar` | El mismo ticket: contiene leche, pan y café |
| `gráfico de ventas que bajan` | El informe de ventas en PDF con un gráfico de barras descendente y después una captura de un panel |
| `a chart going up` | El informe de crecimiento en inglés con un gráfico ascendente |
| `cómo quitar la cal de la cafetera` | El manual de la cafetera |
| `un error al compilar` | Una captura de terminal en la que falla `npm run build` |

Características destacadas:

- **Texto ↔ imagen en un mismo espacio.** Una frase y una foto sobre lo mismo quedan próximas, de modo que una consulta busca en ambos tipos de contenido.
- **Lee el contenido de las imágenes.** Las capturas y páginas escaneadas se encuentran por su contenido visual, sin un paso de reconocimiento óptico de caracteres (OCR).
- **Entre idiomas.** Las consultas en español e inglés devuelven los mismos resultados en los ejemplos mostrados.
- **En local y sin conexión.** Se necesita internet una vez para descargar el modelo; después puedes desconectar la red.
- **Búsqueda con una imagen.** Arrastra una foto a la ventana o pulsa *Find similar* en cualquier resultado.

![Búsqueda de «perro dormido en el sofá»](docs/search-dog.png)

## Inicio rápido

```bash
git clone https://github.com/ericrisco/embeddinggemma2-localsearch.git
cd embeddinggemma2-localsearch/app
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python search.py
```

Después: **Choose folder** → selecciona `demo-folder` → **Index** → espera unos tres minutos → busca.

## Requisitos

| | |
|---|---|
| **Sistema operativo** | Desarrollado y probado en macOS con Apple Silicon. También probado en Windows 11 con GPU NVIDIA (indexación, búsqueda y API). Hay rutas para Linux en el código, pero no se han probado de principio a fin. |
| **Python** | 3.11 (probado). Las versiones 3.12 y 3.13 deberían funcionar si PyTorch dispone de paquetes precompilados para tu plataforma. |
| **Disco** | Unos 3 GB: aproximadamente 1,4 GB para el modelo y 1–1,5 GB para PyTorch y las demás dependencias. |
| **RAM** | Aproximadamente 1 GB de pico al indexar la carpeta de demostración en un Mac. Conviene disponer de al menos 4 GB libres. |
| **GPU** | Opcional. Usa Apple Silicon (Metal/MPS) o NVIDIA (CUDA) cuando están disponibles; en caso contrario, usa la CPU, que indexa mucho más despacio. |
| **Navegador** | Cualquiera moderno. Con Chrome o Edge se abre como una ventana de aplicación independiente. |

No se necesita cuenta ni token de Hugging Face: `google/embeddinggemma-2` se descarga de forma anónima.

## Instalación

### macOS / Linux

```bash
git clone https://github.com/ericrisco/embeddinggemma2-localsearch.git
cd embeddinggemma2-localsearch/app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

En Linux, el selector de carpetas nativo necesita Tk (`sudo apt install python3-tk` en Debian/Ubuntu). Sin él, la aplicación pide escribir la ruta de la carpeta.

### Windows

```powershell
git clone https://github.com/ericrisco/embeddinggemma2-localsearch.git
cd embeddinggemma2-localsearch\app
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Para una GPU NVIDIA, instala primero la versión de PyTorch con CUDA (consulta [pytorch.org](https://pytorch.org/get-started/locally/)) y después ejecuta `pip install -r requirements.txt`.

### Qué se instala

| Paquete | Para qué sirve |
|---|---|
| `sentence-transformers[image]` | Carga EmbeddingGemma 2 y codifica texto e imágenes. |
| `transformers`, `torch` | Entorno de ejecución del modelo. |
| `pymupdf` | Lee los PDF: convierte las páginas en imágenes y extrae su texto. |
| `pillow`, `pillow-heif` | Cargan imágenes, incluidas las fotos HEIC de iPhone. |
| `numpy` | Almacenamiento de vectores y cálculo de similitud. |

La interfaz web es un único archivo HTML, sin paso de compilación ni peticiones externas.

## Uso de la aplicación

```bash
python search.py                  # inicia el servidor y abre una ventana
python search.py --no-window      # solo el servidor → http://127.0.0.1:8765
python search.py --port 9000      # usa otro puerto
```

También puedes hacer doble clic en `app/Open search.command` (macOS) o `app/open_search.bat` (Windows) una vez preparado el entorno virtual.

### 1. Primera ejecución: el modelo

La primera vez, el indicador de arriba a la derecha muestra *Downloading model (first run only)…* mientras descarga `google/embeddinggemma-2` (unos 1,4 GB) en `app/.cache-hf/`. Después, el modelo se carga desde el disco con la red desactivada (`HF_HUB_OFFLINE=1`) y el indicador muestra *EmbeddingGemma 2 · Apple GPU / NVIDIA GPU / CPU*.

![Pantalla de inicio](docs/start.png)

### 2. Seleccionar e indexar una carpeta

**Choose folder** abre el selector de carpetas del sistema. La carpeta se recorre de forma recursiva en busca de:

- Imágenes: `.jpg .jpeg .png .webp .heic .heif .bmp .gif .tif .tiff`.
- PDF: `.pdf`.

Se omiten los archivos y carpetas ocultos (`.git`, `.venv`…) y `node_modules`. Pulsa **Index** para ver una barra de progreso en directo, el archivo que se procesa, contadores (imágenes, PDF y páginas) y el tiempo transcurrido. El índice se guarda, de modo que la próxima vez puedes pulsar **Continue with "…"** y buscar directamente. Vuelve a seleccionar la misma carpeta y pulsa **Index** para actualizarla tras añadir archivos: solo se vuelven a procesar los nuevos o modificados (un archivo se considera sin cambios si conserva el mismo tamaño y fecha de modificación), y se eliminan del índice los borrados.

### 3. Buscar

| Acción | Cómo |
|---|---|
| Buscar por texto | Escribe en el cuadro y pulsa Intro. Puede ser en cualquier idioma. |
| Buscar con una imagen | Pulsa **With an image** o arrastra una imagen a cualquier punto de la ventana. |
| Buscar similares | Abre un resultado → **Find similar**. |
| Filtrar | **All · Photos · Screenshots · PDFs** vuelve a ejecutar la búsqueda actual. |
| Abrir un resultado | Haz clic: las imágenes se amplían y los PDF se abren **en la página coincidente**. |
| Abrir el archivo original | En el visor: **Open file** o **Show in folder**. |
| Mostrar puntuaciones de similitud | Pulsa `s`. |
| Ir al cuadro de búsqueda | Pulsa `/`. |
| Cerrar el visor | `Esc`. |
| Abrir una búsqueda desde un enlace | `http://127.0.0.1:8765/?q=your+query` (útil para demostraciones). |

Cada tarjeta muestra:

- El tipo (**PHOTO / SCREENSHOT / PDF + página**).
- El nombre del archivo.
- Para PDF, el fragmento de la página más parecido a la consulta, con las palabras de esta resaltadas.
- *Matched by how it looks* o *Matched by its text*, según el vector que haya ganado (véase [Cómo funciona](#cómo-funciona)).

El indicador superior derecho se vuelve verde y muestra *Offline · everything on this computer* cuando no hay conexión.

## La carpeta de demostración

`demo-folder/` simula una carpeta de «Descargas» ficticia pero realista. Los nombres de los archivos son deliberadamente poco útiles (`IMG_6991.jpg`, `Screenshot 2026-10-08 at 12.23.58.png`, `doc_scan_0007.pdf`) para que tengas que encontrarlos por su contenido.

Los documentos están en **español** a propósito: la aplicación se creó para un vídeo en español y buscarlos en inglés muestra la búsqueda entre idiomas. Un informe (`Q3_report_EN.pdf`) está en inglés.

### Fotos — 303

En `demo-folder/Photos/`. Hay 45 procedentes de Openverse/Flickr, seleccionadas por tema: perros en sofás, playas al atardecer, lagos de montaña y cumbres nevadas. Las otras 258 son fotos aleatorias de Unsplash, como las que podrían encontrarse en un carrete. Autor y licencia de cada una: [CREDITS.md](CREDITS.md).

### Capturas de pantalla — 15

En `demo-folder/Screenshots/`, todas generadas:

| Muestra | Prueba |
|---|---|
| Panel de facturación de alojamiento web (NubeRack, 58,82 €) | `server invoice` |
| Terminal: falla `npm run build` | `build error` |
| Editor con código de EmbeddingGemma | `python code` |
| Conversación para organizar una cena en un restaurante japonés | `dinner with friends` |
| Estadísticas de estilo YouTube con visualizaciones al alza | `views growing` |
| Hoja de cálculo de gastos de un viaje a Lisboa | `travel expenses` |
| Tienda online: zapatillas de correr naranjas | `sneakers` |
| Tabla de precios de un servicio SaaS | `pricing plans` |
| Panel de ventas descendentes | `sales dropping` |
| Tablero Kanban | `to do list` |
| Página 404 («se lo comió el perro») | `page not found` |
| Correo de confirmación de vuelo (BCN → LIS) | `flight confirmation` |
| Calendario semanal | `calendar` |
| Publicación en una red social («esto es brujería») | `someone saying this is witchcraft` |
| Ajustes de Wi-Fi | `wifi networks` |

### Documentos — 13 PDF (14 páginas)

En `demo-folder/Documents/`:

| Archivo | Contenido |
|---|---|
| `factura_2026_0931.pdf` | Factura de un servidor dedicado (NubeRack Hosting). |
| `FAC-000214.pdf` | Factura de electricidad. |
| `presupuesto_v3_final.pdf` | Presupuesto de reforma de cocina. |
| `doc_scan_0007.pdf` | Contrato de alquiler de dos páginas (permite un perro pequeño). |
| `boarding_pass.pdf` | Tarjeta de embarque Barcelona → Lisboa (aerolínea ficticia). |
| `reserva_confirmada.pdf` | Reserva de hotel en Lisboa. |
| `Q3_informe.pdf` | Informe de ventas del tercer trimestre con un gráfico de barras descendente. |
| `Q3_report_EN.pdf` | Informe de crecimiento del tercer trimestre en inglés con un gráfico ascendente. |
| `manual_es.pdf` | Manual de cafetera expreso con instrucciones de descalcificación. |
| `acta_reunion.pdf` | Acta de reunión del equipo (migración de servidor y prototipo de búsqueda de fotos). |
| `receta.pdf` | Receta de paella. |
| `poliza_2026.pdf` | Póliza de seguro de coche. |
| `certificado.pdf` | Certificado de un curso. |

### Escaneos — 1 PDF

`demo-folder/Scans/SCAN_20261012_0001.pdf` es un ticket de supermercado fotografiado, algo inclinado y con ruido, dentro de un PDF **sin capa de texto**. Solo el codificador de imágenes puede encontrarlo.

![Búsqueda de «ticket del supermercado»](docs/search-receipt.png)

Todas las empresas, personas, cantidades e identificadores de las capturas y los PDF son ficticios.

## Cómo funciona

### Los embeddings en un párrafo

Un modelo de embeddings convierte un contenido en un vector, es decir, una lista de números (768 en EmbeddingGemma 2). Está entrenado para que contenidos de significado parecido tengan vectores similares. EmbeddingGemma 2 tiene un codificador de texto y otro de imágenes que escriben en el **mismo** espacio vectorial; por eso, el vector de *«perro dormido en un sofá»* queda cerca del vector de una foto que muestra justamente eso. La búsqueda se convierte en geometría: generar el embedding de la consulta y encontrar los vectores más cercanos.

### El modelo

| | |
|---|---|
| Modelo | [`google/embeddinggemma-2`](https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2), anunciado por Google el 6 de octubre de 2026; pesos abiertos, Apache 2.0. |
| Modalidades | Texto, código, imágenes, vídeo y audio en un único espacio compartido. |
| Tamaño | 740 millones de parámetros en total. Esta aplicación carga solo los codificadores de texto e imagen, **440 millones**, mediante `config_kwargs={"audio_config": None}`. |
| Salida | Vectores de 768 dimensiones, normalizados con L2 para que el producto escalar sea la similitud coseno. |
| Instrucciones | Las consultas usan `prompt_name="SearchQuery"`, el texto de PDF usa `prompt_name="Document"` y las imágenes no necesitan instrucción. |

### Indexación

```mermaid
flowchart LR
    F[Carpeta] --> I[Imágenes y capturas]
    F --> P[PDF]
    I -->|reducir a 1024 px| IE[Codificador de imágenes]
    P -->|renderizar cada página a 110 dpi| IE
    P -->|extraer texto en fragmentos de 700 caracteres| TE[Codificador de texto]
    IE --> V[(vectors.npy)]
    TE --> V
    V --- J[(index.json: elementos y filas)]
```

- **Fotos y capturas** → se reducen a un máximo de 1024 px (se aplica la orientación EXIF y se admite HEIC) → **1 vector de imagen por archivo**. Los archivos cuyo nombre empieza por *Screenshot*, *Screen Shot* o *Captura* se etiquetan como capturas; los demás, como fotos.
- Las **páginas de PDF** se indexan **dos veces**:
  - La página renderizada como imagen (110 dpi) → **1 vector de imagen**. Permite encontrar páginas escaneadas, gráficos y diseños.
  - El texto de la página, dividido en fragmentos de unos 700 caracteres con 120 de solapamiento → **1 vector de texto por fragmento**. Las páginas con menos de 25 caracteres de texto no reciben vector de texto.
- Un **elemento** es una foto o una página de PDF. Una **fila** es un vector. Cada elemento tiene una fila de imagen y cero o más filas de texto.
- Las imágenes se procesan en lotes de 8 y el texto en lotes de 16, para actualizar el progreso en tiempo real.

En la carpeta de demostración son 333 elementos (303 fotos + 15 capturas + 15 páginas de PDF) y 348 vectores (333 filas de imagen + 15 de texto).

### Búsqueda

1. La consulta se convierte en embedding con la instrucción `SearchQuery` (o, para buscar con una imagen, con el codificador de imágenes).
2. Se compara con cada fila mediante producto escalar. Es una búsqueda exacta por fuerza bruta: unos pocos miles de vectores tardan milisegundos, así que no hay base de datos vectorial.
3. **Mezcla de modalidades.** Las similitudes texto↔texto y texto↔imagen tienen escalas diferentes. Las puntuaciones «buenas» suelen ser mayores para texto↔texto; es la llamada *brecha de modalidad*. Ordenar las puntuaciones sin tratar dejaría una modalidad por encima de la otra. Por eso, en cada consulta se estandariza la puntuación de cada fila **dentro de su propia modalidad**:

   ```
   z = (similitud − media de la modalidad) / desviación típica de la modalidad
   ```

   Esto pregunta «¿cuánto de inusualmente cercana está esta fila respecto a las de su clase?»; así se pueden comparar puntuaciones z entre modalidades.
4. **Códigos exactos.** Los embeddings son imprecisos con identificadores como `NR-2026-0931` o una matrícula. Las palabras de una consulta textual que parecen códigos (al menos 3 caracteres y una cifra) reciben una bonificación fija (`CODE_BOOST`, +5 z) en cada fragmento de texto que las contiene literalmente. Se ignora un código que aparezca en más del 5 % de los fragmentos, como el año `2026`.
5. Cada elemento conserva su **mejor** fila (mayor z). Es lo que indica *Matched by how it looks* / *Matched by its text* en la tarjeta.
6. En páginas PDF, el **fragmento mostrado** es siempre el fragmento de texto más parecido a la consulta, incluso cuando la página haya ganado por su imagen. En el navegador se muestra y resalta la ventana de 220 caracteres con más palabras de la consulta, sin distinguir mayúsculas ni acentos.
7. Se ordenan los resultados por z y se devuelven los 24 primeros. Los filtros descartan los demás tipos antes de aplicar ese límite.

**Find similar** reutiliza como consulta el vector de imagen guardado del elemento y excluye el propio elemento. **Search with an image** reduce la imagen aportada igual que durante la indexación y genera su embedding.

### Calentamiento

La primera pasada de un modelo por la GPU es lenta porque se compilan kernels y se reserva memoria. Justo después de la carga, la aplicación ejecuta algunas codificaciones de prueba (texto, imagen y documento) para que la primera búsqueda real sea rápida.

## Aspectos que conviene observar

Comportamiento real observado en la carpeta de demostración, no solo ejemplos favorables:

- **Lee capturas.** `la factura del servidor` sitúa en primer lugar la *captura* de facturación mediante su vector de **imagen**: el codificador capta el texto representado en la imagen sin usar OCR.
- **Funcionan los escaneos.** El PDF del ticket no tiene capa de texto y aun así es el primer resultado para `ticket del supermercado` y `algo para desayunar`, por la leche, el pan y el café que contiene.
- **Mismos resultados entre idiomas.** `perro dormido en el sofá` y `dog sleeping on the couch` devuelven las mismas tres fotos.
- **Sorpresas entre modalidades.** *Find similar* sobre la foto de un perro dormido devuelve, entre otras fotos de perros, la página 2 del contrato de alquiler con la cláusula que permite un perro pequeño.
- **También falla.** `tweet`, `post on social media` o `kanban board` no muestran primero la captura correcta: sigue ganando la de ajustes de Wi-Fi, mayormente blanca y con unas pocas líneas cortas. En cambio, describir el *contenido* funciona: `someone saying this is witchcraft` encuentra la publicación y `to do list` el tablero Kanban. Las capturas con poco texto son un punto débil.
- **La mayoría de páginas PDF ganan por su vector de imagen** en esta carpeta. Hay muchas más filas de imagen que de texto y eso hace más extremas las puntuaciones z de imagen. Los vectores de texto siguen aportando el fragmento mostrado y ayudan en consultas centradas en texto.

## Rendimiento

Medido en un MacBook Pro con **M4 Pro y 24 GB**, GPU Apple (MPS) y el equipo sin otras tareas:

| | |
|---|---|
| Indexar la carpeta de demostración (333 elementos → 348 vectores) | **2 min 33 s** (~0,45 s por elemento) |
| Pico de RAM durante la indexación | **~1 GB** |
| Búsqueda de texto, mediana de 16 consultas | **36 ms** |
| Primera búsqueda tras arrancar | ~0,3 s |
| Búsqueda con una imagen aportada | ~0,9 s (codificar la imagen es la parte costosa) |
| Buscar similares | < 5 ms (el vector ya está guardado) |
| Descarga del modelo, solo la primera vez | ~1,4 GB |

En Windows 11 con **RTX 5070 Ti (16 GB)**, CUDA y PyTorch 2.14: indexar la carpeta de demostración tarda **~30 s** (pico de 1,5 GB de VRAM) y una búsqueda de texto tiene una mediana de **~89 ms**. Actualizar el índice sin cambios tarda **0,4 s**.

Con otra tarea exigente para la GPU en el mismo equipo (renderizado de vídeo), la indexación tardó aproximadamente el triple. Con CPU cabe esperar una indexación mucho más lenta. Las búsquedas siguen siendo rápidas porque procesar una sola consulta es barato.

## Privacidad y uso sin conexión

- **Tus archivos no salen de tu ordenador.** Las miniaturas, vectores e índice se escriben en `app/indexes/`.
- El servidor escucha solo en **`127.0.0.1`**, por lo que otros dispositivos de la red no pueden acceder. También rechaza peticiones con cabeceras `Host` u `Origin` ajenas, de modo que otras webs abiertas en el navegador no pueden llamar a la API (peticiones entre sitios o DNS rebinding).
- Tras la primera descarga, el modelo se carga con `HF_HUB_OFFLINE=1`: no se vuelve a contactar con Hugging Face.
- La única conexión de red que realiza la aplicación es para el indicador de conexión: cada pocos segundos intenta abrir un socket a `1.1.1.1:53` con un tiempo de espera de 0,8 s. No se envían datos. Si no lo quieres, elimina `online()` de `search.py`.
- La interfaz no carga nada de internet: ni CDN, ni fuentes, ni analítica.

Para comprobarlo: indexa una carpeta, desconecta el Wi-Fi y sigue buscando.

## Formato del índice

Cada carpeta indexada tiene su propio directorio: `app/indexes/<primeros 12 caracteres hexadecimales del sha1 de la ruta>/`:

```
vectors.npy     matriz float32, forma (filas, 768), normalizada con L2
index.json      { "folder", "settings", "items", "rows", "stats" }
thumbs/         00000.jpg, 00001.jpg … una miniatura por elemento (≤ 1024 px)
```

Ejemplo de `index.json`:

```jsonc
{
  "folder": "/path/to/demo-folder",
  "items": [
    { "type": "photo", "path": "...", "rel": "Photos/IMG_6991.jpg",
      "name": "IMG_6991.jpg", "thumb": "00203.jpg", "width": 1024, "height": 768 },
    { "type": "pdf", "path": "...", "rel": "Documents/doc_scan_0007.pdf", "name": "doc_scan_0007.pdf",
      "page": 2, "pages": 2, "thumb": "00325.jpg", "width": 935, "height": 1210, "has_text": true }
  ],
  "rows": [
    { "item": 203, "kind": "image" },
    { "item": 325, "kind": "text", "text": "Quinta — Gastos y suministros…" }
  ],
  "stats": { "date": "…", "photos": 303, "screenshots": 15, "pdfs": 14, "pages": 15,
             "text_chunks": 15, "vectors": 348, "dimensions": 768, "seconds": 152.9,
             "device": "mps:0", "peak_ram_gb": 1.0, "machine": "Apple M4 Pro · 24 GB" }
}
```

`type` es `photo`, `screenshot` o `pdf`; `width`/`height` son las dimensiones de la imagen original o de la página renderizada. `size`/`mtime` (bytes, nanosegundos) identifican los archivos sin cambios al reindexar; `settings` guarda `MODEL_ID`, `IMAGE_SIDE`, `PAGE_DPI`, `CHUNK` y `OVERLAP`, y si cambia cualquiera no se reutiliza nada. La fila `i` de `index.json` corresponde a la fila `i` de `vectors.npy`. `app/indexes/last.txt` recuerda la última carpeta. Elimina `app/indexes/` para olvidar todo.

## API HTTP

La interfaz se comunica con una pequeña API JSON que también puedes usar directamente:

| Método | Ruta | Cuerpo / consulta | Devuelve |
|---|---|---|---|
| GET | `/status` | — | Estado del modelo, dispositivo, indicador de conexión, resumen del índice actual y progreso de indexación. |
| POST | `/pick-folder` | — | `{"folder": "..."}` del diálogo nativo o `{"manual": true}` si no está disponible. |
| POST | `/index` | `{"folder": "...", "rebuild": true}` | Inicia la indexación en segundo plano (consulta periódicamente `/status`). |
| GET | `/search` | `q`, `type` (`all`/`photo`/`screenshot`/`pdf`), `n` | `{"ms", "results": [...]}`. |
| POST | `/search-image` | Bytes originales de imagen, `?type=` | Igual que `/search`. |
| GET | `/similar` | `id`, `type`, `n` | Igual que `/search`. |
| GET | `/thumb/<id>` | — | Miniatura JPEG. |
| GET | `/file/<id>` | — | PDF original o imagen reducida. |
| POST | `/open`, `/reveal` | `{"id": n}` | Abre el archivo o lo muestra en el gestor de archivos. |

```bash
curl -s "http://127.0.0.1:8765/search?q=server%20invoice&n=3" | python3 -m json.tool
```

Cada resultado incluye los campos del elemento más `id`, `matched_by` (`image`/`text`), `snippet`, `similarity` (coseno sin procesar) y `z`.

## Configuración

Constantes al principio de `app/search.py`:

| Constante | Valor predeterminado | Significado |
|---|---|---|
| `MODEL_ID` | `google/embeddinggemma-2` | Modelo de Hugging Face. |
| `IMAGE_SIDE` | 1024 | Tamaño máximo al que se reducen las imágenes antes de generar embeddings. |
| `PAGE_DPI` | 110 | Resolución de renderizado de páginas PDF. |
| `CHUNK` / `OVERLAP` | 700 / 120 | Tamaño y solapamiento de fragmentos de texto PDF, en caracteres. |
| `SKIP_DIRS` | `node_modules`, `__pycache__` | Carpetas que nunca se indexan, además de las ocultas. |
| `CODE_BOOST` | 5.0 | Bonificación z para un fragmento de texto que contiene un código de la consulta. |

Entorno: `HF_HOME` (ubicación de la caché del modelo; por defecto, `app/.cache-hf`). Opciones: `--port`, `--no-window`.

## Limitaciones

- Es una **demostración**, no un producto: no vigila la carpeta. Pulsa **Index** de nuevo al añadir archivos; solo se procesan los cambios.
- La búsqueda por fuerza bruta mantiene todos los vectores en RAM. Es adecuado para miles de elementos; para cientos de miles, usa un índice aproximado (FAISS, HNSW).
- Las puntuaciones son de **similitud, no probabilidades**. Las consultas ambiguas o con matices pueden fallar y la ficha del modelo indica que la calidad varía según el idioma.
- Los PDF largos llevan tiempo: cada página se renderiza y se convierte en embedding (~0,5 s por página en un M4 Pro).
- La mezcla de puntuaciones z es una heurística sencilla. Con muy pocas filas de texto, como en la carpeta de demostración, tienden a dominar las coincidencias de imagen.
- No se indexan vídeo ni audio, aunque el modelo los admite.
- Solo se carga un índice a la vez; al cambiar de carpeta se carga el correspondiente.

## Resolución de problemas

| Problema | Solución |
|---|---|
| `Address already in use` | Hay otra copia ejecutándose. Ciérrala o usa `--port 9000`. |
| El indicador se queda en *Downloading model* | Solo la primera vez: ~1,4 GB. Comprueba los errores de la terminal y tu conexión. |
| *Could not load the model* | Actualiza los paquetes: `pip install -U -r requirements.txt`. La terminal muestra el error completo. |
| La indexación es muy lenta | Probablemente se esté usando la CPU. El indicador muestra el dispositivo. En Mac comprueba que Python es arm64 y no Rosetta. |
| El selector de carpetas no se abre (Linux) | Instala Tk (`python3-tk`). La aplicación permite introducir la ruta como alternativa. |
| Se omiten fotos HEIC | Comprueba que `pillow-heif` esté instalado. |
| Un PDF se abre en una página incorrecta | Algunos visores de PDF del navegador ignoran `#page=`. Usa **Open file**. |

## Estructura del proyecto

```
app/
  search.py              servidor local: carga del modelo, indexación, ordenación y API HTTP
  web/index.html         toda la interfaz (HTML + CSS + JS, sin dependencias ni compilación)
  requirements.txt
  Open search.command    lanzador para macOS (doble clic)
  open_search.bat        lanzador para Windows
demo-folder/
  Photos/                303 fotos (CC BY / CC BY-SA / CC0 / Unsplash)
  Screenshots/           15 capturas generadas
  Documents/             13 PDF generados
  Scans/                 1 ticket «escaneado» en un PDF solo de imagen
tools/
  generate_demo_files.py        genera las capturas y los PDF (Chrome sin interfaz)
  download_openverse_photos.py  fotos CC de Openverse por tema
  download_unsplash_photos.py   fotos aleatorias de Unsplash mediante Lorem Picsum
  provenance_*.json             autor, licencia y origen de cada foto
docs/                    capturas usadas en este README
CREDITS.md               atribuciones de las fotos
LICENSE                  MIT (solo código)
```

## Regeneración de la carpeta de demostración

No es necesario: está incluida en el repositorio. Los scripts están disponibles por transparencia y para reutilizarlos.

```bash
cd app && source .venv/bin/activate && cd ..
python tools/generate_demo_files.py          # capturas + PDF (necesita Google Chrome; editar CHROME en Windows/Linux)
python tools/download_openverse_photos.py    # fotos CC por tema (Openverse limita la frecuencia: es lento)
python tools/download_unsplash_photos.py     # fotos aleatorias de Unsplash
```

El generador usa una semilla aleatoria fija, por lo que los nombres de los archivos son idénticos en cada ejecución.

## Créditos y licencia

- **Código:** [MIT](LICENSE), © 2026 Eric Risco.
- **Modelo:** [EmbeddingGemma 2](https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2) de Google, Apache 2.0. No está incluido en el repositorio: se descarga de Hugging Face en la primera ejecución.
- **Fotos:** CC BY, CC BY-SA, CC0 y licencia Unsplash. Los autores y las fuentes están en [CREDITS.md](CREDITS.md). La licencia MIT no se aplica a las fotos.
- **Capturas y PDF:** generados para esta demostración. Todas las empresas, personas y cantidades son ficticias.

Creado para un vídeo del canal de YouTube [@ericrisco](https://youtube.com/@ericrisco), en español, sobre lo que permite hacer EmbeddingGemma 2 en tu propio ordenador.

---

# 5. Adaptar el proyecto a un nuevo modelo de embeddings

Adapta este proyecto para sustituir EmbeddingGemma 2 local por el modelo gratuito `nvidia/llama-nemotron-embed-vl-1b-v2:free` de OpenRouter. Mantén la búsqueda de texto e imágenes y el almacenamiento local de índices. Revisa antes el código y la disponibilidad del modelo. No uses ni expongas mi API key sin indicarme cómo configurarla de forma segura. Prueba primero con archivos de ejemplo.

## Adaptación para OpenRouter

La aplicación conserva la preparación de imágenes y PDF, el cálculo de similitudes y los índices locales. La diferencia es que **envía las imágenes preparadas, el texto extraído y las consultas a OpenRouter** para obtener los vectores. Necesita conexión a Internet. No envíes documentos privados sin revisar las condiciones de OpenRouter y del proveedor.

El modelo solicitado es exclusivamente `nvidia/llama-nemotron-embed-vl-1b-v2:free`: no se cambia automáticamente a un modelo de pago. Su precio publicado era cero al consultarlo, pero pueden existir límites y la disponibilidad y las condiciones pueden cambiar. La presencia de una clave no garantiza que sea válida ni que el modelo esté disponible.

Los índices hechos con EmbeddingGemma 2 no son compatibles con el nuevo modelo: la aplicación no los cargará ni reutilizará. Al indexar de nuevo la misma carpeta, un índice anterior existente se sustituirá después de completar la nueva indexación. Si necesitas conservarlo, haz una copia antes de reindexar. Los archivos originales no se modifican.

### Preparación en Windows

Sigue el [apartado 0](#0-cómo-arrancar-la-aplicación-en-windows) para arrancar la aplicación. La aplicación indica que está configurada si encuentra la clave, pero **solo una petición real confirma si la clave y el servicio funcionan**.

Para las primeras pruebas, selecciona únicamente `demo-pequena/`. Indexar envía sus imágenes y texto al servicio; buscar por texto o por una imagen nueva también envía esa consulta. La búsqueda de similares a partir de un elemento ya indexado utiliza sus vectores guardados. El modelo remoto puede producir resultados distintos del modelo original.

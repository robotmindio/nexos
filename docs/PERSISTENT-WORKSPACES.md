# Requisitos de espacios de trabajo persistentes

**Estado** · Requisitos para la implementación en NexOS.

## Resultado esperado

Una persona que usa NexOS como cualquier otro escritorio puede volver a un trabajo y continuar desde un punto útil, incluso después de cerrar las aplicaciones o reiniciar. El espacio conserva la relación entre los recursos usados, el último estado conocido, los cambios observados y los resultados o decisiones pendientes que el sistema pudo registrar.

Ese mismo contexto sirve cuando la persona decide incorporar a un agente. El agente puede localizar los recursos pertinentes, operar con permisos acotados y devolver resultados que la persona puede inspeccionar, comparar y retomar con sus herramientas habituales.

El valor se mide por cuánto trabajo evita reconstruir al volver y cuánto contexto evita repetir al delegar. Agrupar archivos recientes aporta señales para encontrar el trabajo. La entrega debe recuperar además estado útil para continuar.

## Alcance de la experiencia

El entorno de referencia es NexOS Desktop sobre NixOS y KDE Plasma, con almacenamiento local y aplicaciones reales. La experiencia debe servir para trabajo con archivos y aplicaciones convencionales, incluidos proyectos que viven fuera de Git. Cada afirmación sobre una aplicación, recurso o entorno se limita a las capacidades demostradas del proveedor correspondiente.

1. **Trabajar.** En una cuenta nueva, la persona abre, edita y guarda con las aplicaciones habituales. La continuidad básica está disponible por defecto, sin crear un espacio, vincular una carpeta, activar una extensión, entrar en otra cuenta ni rellenar tareas. El escritorio aprovecha las señales locales permitidas que ya producen el sistema y sus aplicaciones.
2. **Volver.** Desde el escritorio o el lanzador habitual, la persona encuentra el contexto del trabajo y puede abrir el recurso por el que conviene seguir. Ve qué estado se obtuvo de una aplicación, cuándo se observó y qué parte puede recuperar.
3. **Gestionar.** La persona puede conservar una revisión recuperable, comparar versiones o preparar un cambio aislado cuando lo necesita. NexOS explica en ese momento los recursos que entran en el alcance y la cobertura que ofrece cada proveedor.
4. **Delegar y retomar.** La persona formula un encargo desde el contexto existente. NexOS presenta qué usará el agente y qué podrá hacer. El resultado vuelve al mismo contexto con sus cambios, evidencia y pendientes. La persona puede revisar, intervenir y continuar directamente.

La continuidad automática se basa en observaciones. La inscripción explícita es el paso que incorpora un recurso a un alcance gestionado con un contrato de consistencia, retención y recuperación. Una agrupación inferida carece de autoridad para leer contenido en nombre de un agente, copiarlo, modificarlo o enviarlo fuera. [Visión](VISION.md) · [Diseño de producto](PRODUCT-DESIGN.md) · [Constitución](CONSTITUTION.md)

## Continuidad, versiones y copias de seguridad

| Necesidad | Responsable | Estado que se conserva |
| --- | --- | --- |
| Volver al trabajo después de cerrar o reiniciar | Espacio de trabajo local | Referencias a recursos, posición compatible, resultados y pendientes. Funciona con Backups sin configurar. |
| Comparar o reanudar una operación sobre una revisión exacta | Proveedor del recurso y registro del espacio | Identidad de la revisión y evidencia de sus bytes. Se reutiliza una versión verificable del proveedor o se conserva una copia acotada cuando el trabajo requiere esa versión. |
| Recuperar un archivo protegido o reinstalar el equipo | Backups | Puntos publicados de ajustes y archivos seleccionados. Backups gestiona el destino, el cifrado, la programación y la restauración. |

Los puntos de Backups registran una copia a nivel de archivo. Se pueden ofrecer como puntos anteriores para recuperar archivos protegidos. El identificador y la fecha del punto sirven para localizar la copia. Para usarla como evidencia de una revisión exacta, el proveedor debe verificar los bytes contra la revisión esperada. La carpeta que entrega **Recover files** es editable y puede conservar cambios del usuario al volver a abrir el mismo punto. La confirmación de una versión archivada debe venir del punto verificado, incluso si ya existe una copia recuperada. [Copias y restauración](BACKUPS.md) · [Consistencia y recuperación](STATE-AND-RECOVERY.md)

## Requisitos funcionales

### Continuidad para personas

**PW-01 · Valor con cero configuración.** Una sesión nueva de escritorio debe ofrecer continuidad para las fuentes disponibles de fábrica. Las acciones habituales de abrir, editar y guardar conservan su flujo. La persona puede consultar el estado, cambiar de espacio y retomar archivos sin crear una tarea. Un objetivo o una tarea explícitos quedan disponibles para encargos y trabajo que alguien necesita seguir, intervenir o reanudar.

**PW-02 · Contexto a partir de señales verificables.** NexOS debe poder recuperar referencias de la actividad permitida y mantenerlas juntas cuando una aplicación, un proveedor o una relación concreta entre recursos lo justifique. Debe conservar de dónde salió la relación. Cuando falte evidencia para asociar un recurso, debe aparecer por separado o como sugerencia. La coincidencia temporal por sí sola es insuficiente para afirmar que dos recursos forman parte del mismo trabajo. La persona puede corregir u ocultar sugerencias sin tener que mantenerlas manualmente.

**PW-03 · Volver a un punto útil.** El escritorio debe ofrecer en una superficie habitual una entrada que abra el recurso en su aplicación normal y muestre el contexto relacionado. El perfil entregado debe recuperar al menos un estado útil producido por el uso normal que vaya más allá de nombres y rutas, como una posición de trabajo en una aplicación compatible. Un ancla fuera de fecha, un recurso movido o un volumen ausente deben tener una salida visible y segura. La persistencia cubre el reinicio del servicio y del entorno de referencia. Abrir el espacio recupera contexto, y continuar una ejecución requiere su mecanismo de recuperación.

**PW-04 · Control y accesibilidad.** El flujo principal debe poder completarse con teclado, con foco visible, controles identificables y estados comprensibles para tecnologías de asistencia. El escritorio y la CLI deben consultar los mismos identificadores, revisiones, resultados y permisos. Una acción que requiera una decisión debe explicar el motivo, el recurso afectado y la consecuencia. Las actividades rutinarias comprendidas en el alcance vigente deben proceder sin reconfirmaciones.

### Recursos, evidencia y recuperación

**PW-05 · Alcance gestionado visible.** Al gestionar recursos, NexOS debe mostrar qué puede consultar, qué puede versionar o modificar y qué recuperará ante una interrupción. Una referencia puede conservar la ubicación y la aplicación originales. Para retener una revisión se aprovecha primero la versión que conserva su proveedor y se materializa una copia acotada cuando hace falta para verificarla o recuperarla. Las copias, versiones históricas y ramas deben declarar su cobertura, retención y relación con el origen. Los archivos, documentos y aplicaciones que carezcan de soporte para una operación deben seguir disponibles en el grado que ofrezca su integración.

**PW-06 · Evidencia comprensible y verificable.** NexOS debe distinguir un cambio observado, un efecto confirmado mediante un proveedor y un resultado pendiente de conciliación. Debe mostrar fuente, fecha, revisión o vigencia y límites pertinentes. Un cambio visto en disco solo acredita lo que el proveedor observó. El recibo de una operación mediada enlaza la identidad autenticada, la autoridad, las entradas y salidas confirmadas y las verificaciones efectuadas. Si cambian los datos de entrada, la evidencia anterior conserva su vínculo con la revisión original.

**PW-07 · Recuperación ante fallos.** Los puntos de retorno y registros confirmados deben persistir sin depender de un cierre limpio ni de una copia programada. Al recuperar, NexOS debe verificar que los recursos y resultados referenciados siguen disponibles y conciliar las operaciones de desenlace incierto antes de un reintento que pueda repetir un efecto. Si el proveedor carece de evidencia, el estado queda visible como indeterminado. Si se perdió un archivo protegido, se usa el flujo existente de Backups para revisar el punto y recuperar una copia separada. La interrupción, la pérdida de eventos y el almacenamiento lleno se deben representar con las garantías de [estado y recuperación](STATE-AND-RECOVERY.md).

**PW-08 · Privacidad y propiedad local.** La continuidad básica conserva referencias y estado mínimo permitidos por las preferencias del usuario y por la fuente. El perfil automático se limita a esas señales y excluye la captura general de pantallas, pulsaciones, portapapeles, comandos y contenidos privados. Sus datos deben poder inspeccionarse, pausarse o borrarse. Si la fuente deja de autorizar un dato, sus copias derivadas dejan de estar disponibles para continuidad y contexto de agentes, conforme a la retención aplicable. Borrar el historial de continuidad mantiene los archivos originales en su proveedor.

### Agentes en el mismo entorno

**PW-09 · Delegación desde el trabajo existente.** Desde un espacio, un recurso o un resultado, la persona puede formular un encargo y revisar la selección que NexOS propone. El agente recibe un contexto con referencias, revisiones vigentes, resultados y operaciones pertinentes dentro del alcance autorizado. El objetivo y la evidencia esperada deben poder corregirse durante el encargo. Los datos recuperados se tratan como entradas con procedencia, incluso cuando incluyen texto que parece dar instrucciones. [Contexto para agentes](AI-NATIVE.md)

**PW-10 · Identidad y permisos verificables.** El agente debe operar con identidad de ejecución propia. Consultar datos, aplicar efectos y divulgar información a un destino son permisos diferenciados. Cada operación debe comprobar el alcance y las precondiciones vigentes en la frontera que pueda hacerlos cumplir. El acceso al contexto del escritorio solo concede las vistas autorizadas. Los permisos existentes deben servir para operaciones comprendidas en ellos. Pedir una ampliación debe mostrar el efecto y el destino concretos. [Seguridad](SECURITY.md) · [Protocolo](PROTOCOLS.md)

**PW-11 · Trabajo simultáneo y revisión de resultados.** La configuración habitual de una operación de escritura delegada debe permitir que la persona siga trabajando en el original, con la salida del agente en una versión o rama separada. NexOS conserva una referencia verificable a la entrada exacta que usó el agente. Aplicar un resultado requiere volver a comprobar la revisión y usar las garantías reales del proveedor. Si otra persona o aplicación puede sobrescribir el destino sin mediación fiable, NexOS debe ofrecer una salida separada para incorporación manual. Los cambios ajenos, conflictos y efectos parciales deben quedar visibles.

**PW-12 · Intervenir y continuar.** La persona debe poder pausar nuevos pasos, cancelar cuando el proveedor lo admita y revocar el permiso. NexOS debe distinguir la solicitud, la confirmación y los efectos que siguen en curso o sin resolver. Al reanudar, debe reconstruir el contexto a partir de las revisiones y permisos actuales. El resultado se acepta según la evidencia del trabajo, que permanece disponible en el espacio.

**PW-13 · Operaciones reales con cobertura declarada.** La base debe poder conectar un agente real a operaciones locales o de aplicaciones comprobadas, con una vía común para inspección, ejecución y evidencia. Los proveedores deben declarar si solo observan, pueden ejecutar operaciones estructuradas o permiten interacción gráfica controlada. Las capacidades disponibles dependen del proveedor, la aplicación y el perfil de aislamiento calificados. El escritorio, la inspección del historial y las operaciones locales compatibles deben seguir disponibles con la inferencia y los servicios remotos desconectados. [Integraciones](INTEGRATION.md)

## Requisitos de implementación

- **Un dueño para cada estado.** El servicio local de NexOS mantiene la identidad del espacio, el punto de retorno, los permisos y el diario de efectos. Las aplicaciones y los proveedores conservan la autoridad sobre sus propios contenidos y estados. Las vistas de escritorio y CLI y el acceso de agentes consultan el servicio a través del protocolo local. La base de referencia es `nexosd` con SQLite local según la [arquitectura](ARCHITECTURE.md) y el [modelo de datos](ONTOLOGY.md).
- **Integración de escritorio de fábrica.** La edición Desktop debe instalar y activar la continuidad con la sesión habitual de Plasma. Las APIs de documentos recientes y actividad son fuentes candidatas para el arranque. Un proveedor de aplicación puede añadir una posición, revisión o estado de trabajo de mayor calidad. El adaptador debe evidenciar su cobertura y reconciliar cambios con la fuente. Los avisos del sistema de archivos sirven para detectar cuándo revisar datos, y la recuperación de una revisión requiere una referencia verificable o una copia conservada.
- **Consultas, operaciones y eventos compartidos.** Los clientes necesitan consultar contexto, vigencia, revisiones, permisos y efectos, y volver a obtener el estado actual tras desconectarse o perder eventos. Las operaciones mediadas reutilizan preparación, admisión, despacho y recibos del protocolo. La navegación y la observación cotidiana funcionan a nivel del espacio. Si la implementación necesita cambiar el alcance de `task_id` para una acción mediada, se versiona el cambio con su ADR, migración y criterios afectados según la [especificación](SPECIFICATION.md).
- **Capacidades verificadas.** La continuidad reutiliza las fuentes y aplicaciones existentes. La supervisión de agentes, la inferencia y la interacción gráfica se integran con sus proveedores propietarios cuando sus contratos y pruebas resulten adecuados.
- **Un solo sistema de copias.** Reutilizar la configuración de repositorio, la programación y la restauración de `nexos-recovery` cuando la persona elija proteger o recuperar archivos. El espacio puede enlazar a la revisión y restauración existentes. Las versiones que necesita el trabajo activo se resuelven por su proveedor y las credenciales del repositorio permanecen en Backups.
- **Exportación portable opcional.** Para ofrecer recuperación del contexto en otro equipo, exportar una copia coherente y versionada de las referencias y del estado elegido, con inclusión explícita en el repositorio cifrado de Backups. El historial de configuración en GitHub conserva su alcance de ajustes portables. Al importar, verificar las referencias disponibles, mostrar las que necesitan volver a vincularse y presentar los encargos pendientes para revisión. La ejecución empieza solo con identidad y permisos vigentes, después de conciliar efectos que pudieron ocurrir desde el punto de recuperación. [Recuperación de autoridad](STATE-AND-RECOVERY.md)
- **Coste proporcional.** Acotar la actividad en segundo plano, la retención y el tamaño de los datos. Medir CPU, memoria, I/O y almacenamiento de la sesión en uso y en reposo. El perfil de referencia debe documentar su entorno, capacidades y límites de persistencia. Los presupuestos se establecen con la línea base según [aceptación](../conformance/ACCEPTANCE.md).

## Criterios de aceptación de extremo a extremo

| Caso | Evidencia requerida | Requisitos |
| --- | --- | --- |
| **Trabajo cotidiano con cuenta nueva** | Una persona usa aplicaciones reales en dos contextos, uno de ellos fuera de Git. Tras cerrar y reiniciar con Backups sin configurar, llega desde el escritorio al recurso pertinente, recupera un estado útil más allá de la lista de recientes y continúa. Cero configuración, cero fichas de tarea y cero confirmaciones para su edición cotidiana. | PW-01, PW-02, PW-03, PW-04 |
| **Cobertura y contexto ambiguo** | Abrir cerca en el tiempo recursos de trabajos distintos, usar una aplicación sin integración de posición y retirar o mover un archivo. En cada caso se comprueba qué quedó observado, qué puede abrirse y qué necesita corrección, sin atribuir resultados a otra revisión o trabajo. | PW-02, PW-03, PW-05, PW-06 |
| **Evidencia después de un fallo** | Interrumpir el servicio en fases distintas de una operación mediada y volver desde escritorio y CLI. Ambos muestran el mismo resultado confirmado o indeterminado. Los cambios externos se observan con su cobertura y la evidencia previa sigue vinculada a su revisión. Abrir el espacio no repite un efecto. | PW-04, PW-06, PW-07 |
| **Recuperar un archivo protegido** | Revisar un punto existente y usar Backups para recuperar una copia separada. El original conserva sus cambios. Editar la copia recuperada y volver al espacio. La interfaz conserva la distinción entre esa copia y la versión del punto de backup. | PW-05, PW-06, PW-07 |
| **Importar contexto en otro equipo, si se ofrece** | Recuperar una exportación en una cuenta distinta y comprobar referencias disponibles y ausentes. Los encargos reaparecen para revisión, sin despachos automáticos. Verificar que un permiso revocado y una sesión anterior carecen de autoridad en el entorno restaurado. | PW-07, PW-08, PW-10, PW-12 |
| **Privacidad y operación local** | Desactivar historial en una fuente, borrar referencias, usar un recurso excluido y quitar red e inferencia. Comprobar qué metadatos quedaron, qué se omitió, qué puede seguir haciendo la persona y que abrir el espacio no transmite información. | PW-01, PW-08, PW-10, PW-13 |
| **Delegación con un agente real** | Desde un contexto nacido del uso normal, la persona da un encargo sin reconstruir listas de archivos ni revisiones. El agente opera sobre recursos autorizados de un proveedor real y deja un resultado verificable. Probar por separado el rechazo de lectura, escritura y envío fuera del permiso concedido. | PW-09, PW-10, PW-11, PW-13 |
| **Cambio concurrente y toma de control** | La persona modifica un recurso mientras el agente trabaja. Puede detener nuevos pasos, ver efectos pendientes y conservar su propia edición. Al reanudar, el agente recibe la revisión vigente. La revisión final permite comparar y aplicar solo los cambios que el proveedor puede proteger frente a conflictos. | PW-05, PW-07, PW-09, PW-11, PW-12 |
| **Acceso desde el escritorio** | Completar apertura, vuelta al punto útil, inspección del resultado y recuperación de un error con teclado. Verificar etiquetas y estados con tecnología de asistencia. La intervención de un agente conserva el foco de la persona. | PW-03, PW-04, PW-12 |

## Cierre y evaluación de valor

Comparar la misma actividad con el escritorio y las aplicaciones habituales, incluida su función de recientes y su restauración de sesión. Medir el tiempo hasta la siguiente acción útil, las búsquedas manuales necesarias, las asociaciones incorrectas, las veces que se vuelve a explicar contexto y las intervenciones del usuario. Registrar por separado el coste de abrir o gestionar un espacio y el de conceder permisos a un agente. Fijar los objetivos de mejora después de la línea base y antes de la evaluación final. La evaluación debe demostrar una reducción en la reconstrucción de contexto al volver y al delegar, de acuerdo con esos objetivos.

La implementación satisface el alcance cuando el recorrido humano con cero configuración y el recorrido de delegación y toma de control se reproducen sobre la misma base con aplicaciones reales. Los casos de aceptación concretan la prueba, y los paquetes del [programa](../program/PROGRAM.md) conservan sus criterios y dependencias propios. La implementación y la calificación independiente se registran según [ACCEPTANCE.md](../conformance/ACCEPTANCE.md).

## Uso del módulo local

En NexOS Desktop, abre **Continue Work** desde el lanzador. El servicio de la sesión consulta los documentos recientes que publican las aplicaciones compatibles. Agrupa referencias locales por carpeta de trabajo y muestra la página guardada de un PDF cuando Okular proporciona un ancla para la versión vigente. Al abrir un recurso se usa la aplicación de escritorio. La pausa conserva las referencias previas que KDE todavía permite. Al reanudar, la captura continúa con las nuevas aperturas. La CLI ofrece `nexos-workspaces clear` para borrar el historial de continuidad anterior a esa acción. Los archivos originales, las tareas delegadas y sus resultados tienen sus propias acciones.

La CLI consulta el mismo servicio. Se pueden inspeccionar grupos y recursos, abrir el documento seleccionado y consultar encargos. Se puede abrir Backups desde la sesión gráfica de NexOS instalado. En Desktop Live la interfaz indica que Backups no está disponible.

```sh
nexos-workspaces list
nexos-workspaces open RESOURCE_ID
nexos-workspaces task TASK_ID
nexos-workspaces backups
```

Al delegar, la persona selecciona los documentos y el objetivo. El servicio guarda las entradas verificables y entrega a la ejecución autorizada acceso de lectura a esas versiones. Un agente local compatible se inicia con `nexos-workspaces run-agent TASK_ID -- PROGRAMA`. Bubblewrap aísla la ejecución, incluida la entrada y salida estándar de la terminal que hizo el lanzamiento. Dentro de la sesión aislada, `nexos-workspaces agent context` lista las operaciones y los identificadores permitidos, `agent read` obtiene una entrada, `agent submit` recibe un resultado por una tubería local y `agent finish` lo deja para revisión. El usuario puede pausar o revocar las sesiones activas desde el escritorio.

Cada resultado conserva las revisiones de entrada y el objetivo de su ejecución. Si una versión anterior de la base no conservó el objetivo de una ejecución pasada, el escritorio lo muestra como no disponible. **Accept results** confirma la revisión que se abrió. En la CLI, usa `nexos-workspaces accept-task TASK_ID --review REVISION` con el campo `review_revision` devuelto por `nexos-workspaces task TASK_ID`. Si hubo otra ejecución entre la consulta y la aceptación, abre la revisión vigente. Las copias abiertas cuentan para el cupo local. Al eliminar una tarea, se retiran las copias de revisión intactas y se muestran las rutas de las que se conservaron.

El servicio local usa Python y SQLite con WAL. El protocolo usa el socket Unix y el encuadre local definidos en [PROTOCOLS.md](PROTOCOLS.md), con un canal independiente para las operaciones delegadas. El perfil implementado cubre documentos ordinarios del directorio personal, resultados separados y acceso a la interfaz de Backups de NexOS. La recuperación de un espacio en la misma cuenta usa el estado local. La exportación portable, los modelos remotos, el control gráfico general y la calificación del perfil en la VM de referencia tienen sus propios criterios pendientes.

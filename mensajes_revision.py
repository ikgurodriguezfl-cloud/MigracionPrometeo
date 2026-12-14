"""Textos para la pantalla de revisión. El historial conserva los diagnósticos originales."""
from collections import defaultdict
import re
from itertools import groupby

from validacion_marc import ERROR


_AVISOS = {
    '001': 'Otra ficha tiene el mismo número de registro. Comprueba si se trata de la misma obra.',
    '020': 'La ficha no incluye el ISBN. Si aparece en el libro, agrégalo.',
    '020$a': 'El ISBN parece incorrecto. Compáralo con el que aparece en el libro.',
    '041$a': 'La ficha indica dos idiomas distintos como idioma principal. Comprueba cuál corresponde.',
    '082': 'La ficha no indica qué edición de la clasificación Dewey se usó. Puedes dejarla sin confirmar.',
    '100': 'Falta identificar al autor principal o el título que reúne las versiones de la obra. Revisa la portada.',
    '300$a': 'Falta indicar cuánto ocupa la obra, por ejemplo, el número de páginas o volúmenes.',
    '650': 'La ficha no indica de qué trata la obra. Agrega el tema si lo conoces.',
    '952$a': 'Falta indicar la biblioteca de origen.',
    '952$b': 'Falta indicar la biblioteca actual.',
    '952$y': 'Falta indicar el tipo de material, por ejemplo, libro o revista.',
}
_PUBLICACION = {
    'a': 'Falta el lugar de publicación. Revisa si aparece en la obra.',
    'b': 'Falta el nombre de la editorial. Revisa si aparece en la obra.',
    'c': 'Falta la fecha de publicación. Revisa si aparece en la obra.',
}
_MATERIAL = 'Faltan algunas características del material. Compáralas con la ficha original.'
_IDIOMA = 'No se reconoció el idioma de la obra. Verifica en qué idioma está escrita.'
_DEWEY_ANTERIOR = 'Al migrar no se pudo confirmar la edición de Dewey.'
_ISBN_ANTERIOR = 'Al migrar, la ficha todavía no tenía ISBN.'


def _aviso(campo, detalle):
    """Traduce el diagnóstico técnico a un mensaje de revisión."""
    etiqueta, _, sub = campo.partition('$')
    if etiqueta in ('260', '264', '260/264'):
        return _PUBLICACION.get(sub, detalle)
    if campo == '008':
        if detalle.startswith('Hay posiciones'):
            return _MATERIAL
        if detalle.startswith('El año'):
            return 'La ficha muestra dos años de publicación distintos. Revisa la fecha en la obra.'
    return _AVISOS.get(campo, detalle)


def mensaje_actual(incidencia):
    """Presenta una incidencia vigente y conserva el detalle de los errores."""
    if incidencia.gravedad == ERROR:
        return incidencia.texto()
    campo = incidencia.campo + ('$' + incidencia.subcampo if incidencia.subcampo else '')
    if incidencia.codigo.startswith('isbn:'):
        return f'El ISBN {incidencia.codigo[5:]} parece incorrecto. Compáralo con el que aparece en el libro.'
    return _aviso(campo, incidencia.detalle)


def observacion_guardada(original):
    """Interpreta un diagnóstico del historial y omite los avisos retirados."""
    campo, _, texto = original.partition(': ')
    if texto.startswith('Advertencia · '):
        detalle = texto.split(' · ', 2)[-1]
        if campo == '008' and detalle.startswith('Hay posiciones de material sin codificar'):
            return None
        return _aviso(campo, detalle.rsplit(' [', 1)[0])
    if campo == '082' and texto.startswith('Error · 082 ') and 'Indicador 1 de Dewey' in texto:
        return _DEWEY_ANTERIOR
    if texto.startswith('Ambiguo: Posiciones incompatibles con libros'):
        return None
    biblioteca = re.search(r"Biblioteca='([^']+)' no tiene correspondencia", texto)
    if biblioteca:
        return (f'No se pudo asignar la biblioteca de origen con código {biblioteca[1]}. '
                'Pide al administrador que indique a qué sucursal corresponde.')
    if texto.startswith('Ambiguo: ISBN con formato'):
        isbn = texto.rsplit(': ', 1)[-1].removesuffix('.')
        return f'El ISBN {isbn} parece incorrecto. Compáralo con el que aparece en el libro.'
    if texto.startswith(('Ambiguo: El idioma no coincide', 'Ambiguo: El idioma de DatosFijos')):
        return _IDIOMA
    if texto.startswith('Ambiguo: Los idiomas de DatosFijos'):
        return _AVISOS['041$a']
    if texto.startswith('Ambiguo: La publicación no separa'):
        return 'El lugar de publicación y la editorial aparecían juntos. Se guardó el texto completo.'
    if texto.startswith('Ambiguo: No se pudo separar la fecha'):
        return 'No se pudo distinguir la fecha entre los datos de publicación.'
    if texto.startswith('Ambiguo: Fuente de catalogación'):
        return 'No se reconoció quién elaboró la ficha. Se conservó el dato original.'
    return original


def _numeros(numeros):
    """Agrupa números consecutivos de ejemplares para abreviar el texto."""
    tramos = []
    for _, grupo in groupby(enumerate(sorted(set(numeros))), key=lambda par: par[1] - par[0]):
        valores = [n for _, n in grupo]
        tramos.append(str(valores[0]) if len(valores) == 1 else f'{valores[0]} a {valores[-1]}')
    return ', '.join(tramos)


def texto_revision(incidencias, originales):
    """Agrupa incidencias vigentes y muestra el historial cuando aporta contexto."""
    # Una ficha válida muestra solo su resultado vigente.
    if not incidencias:
        return 'Ficha válida para exportación.', 0

    actuales = {}
    ejemplares = defaultdict(list)
    for incidencia in incidencias:
        mensaje = mensaje_actual(incidencia)
        actuales[mensaje] = mensaje
        if incidencia.campo == '952' and incidencia.gravedad != ERROR:
            ejemplares[mensaje].append(incidencia.ocurrencia)
    origen, actual = _AVISOS['952$a'], _AVISOS['952$b']
    combinadas = origen in ejemplares and ejemplares[origen] == ejemplares.get(actual)
    visibles = actuales.copy()
    if combinadas:
        visibles.pop(actual)
        ejemplares.pop(actual)
        visibles[origen] = 'Falta indicar la biblioteca de origen y la biblioteca actual.'
    for mensaje, numeros in ejemplares.items():
        grupo = 'Ejemplar' if len(numeros) == 1 else 'Ejemplares'
        visibles[mensaje] = f'{grupo} {_numeros(numeros)}. {visibles[mensaje]}'
    anteriores = {}
    for original in originales:
        mensaje = observacion_guardada(original)
        if mensaje is not None and mensaje not in actuales:
            if mensaje == _AVISOS['020']:
                mensaje = _ISBN_ANTERIOR
            anteriores[mensaje] = None
    if _AVISOS['082'] in actuales:
        anteriores.pop(_DEWEY_ANTERIOR, None)
    bloques = []
    if not any(i.gravedad == ERROR for i in incidencias):
        bloques.append('Puedes continuar. Estos avisos no impiden exportar la ficha.')
    bloques.extend(visibles.values())
    if anteriores:
        bloques.append('Al migrar esta ficha se observó lo siguiente')
        bloques.extend(anteriores)
    return '\n\n'.join(bloques), len(visibles)

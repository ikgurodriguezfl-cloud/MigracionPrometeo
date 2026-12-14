"""Prueba manual de conexión MySQL para un entorno local."""

import os

import pymysql

try:
    conn = pymysql.connect(
        host='localhost',
        port=3306,
        user='root',
        password=os.environ['PROMETEO_MYSQL_PASSWORD'],
        database='prometeo_marc',
        charset='utf8mb4'
    )
    print("¡Conexión exitosa!")
    conn.close()
except Exception as e:
    print("Error de conexión:", e)
espera = input()
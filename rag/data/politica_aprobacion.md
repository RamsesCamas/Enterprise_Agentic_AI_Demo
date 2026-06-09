# Política de aprobación de órdenes de compra

Toda orden de compra (purchase order) generada por el agente es una **propuesta**
y requiere revisión humana antes de ejecutarse. Ninguna escritura al ERP ocurre
sin aprobación (Human-in-the-Loop).

## Umbrales
- Órdenes con monto total **menor o igual a 50,000 MXN**: requieren aprobación
  de un operador de inventario.
- Órdenes con monto total **mayor a 50,000 MXN**: requieren aprobación de un
  gerente de compras. El agente las marca para escalamiento.

## Límites por línea
- Máximo 2000 unidades por línea de producto.
- El proveedor debe pertenecer al catálogo de proveedores aprobados.

## Registro
Toda orden aprobada queda registrada en Odoo (`purchase.order`) con el usuario
agente como creador y la marca de tiempo de aprobación.

# Política de reabastecimiento

Cuando el inventario disponible (on-hand) de un producto cae por debajo de su
**punto de reorden** (cantidad mínima definida en la regla de stock), se debe
generar una propuesta de reabastecimiento.

## Cantidad a pedir
La cantidad sugerida lleva el inventario hasta su **nivel máximo**:

    cantidad_sugerida = stock_máximo − on_hand_actual

Esta cantidad debe redondearse hacia arriba para respetar el **pedido mínimo
(MOQ)** del proveedor correspondiente. Si la cantidad sugerida es menor al MOQ,
se pide el MOQ.

## Prioridad
Los productos con mayor déficit relativo (más por debajo de su mínimo) se
atienden primero. Productos agotados (on-hand = 0) son prioridad crítica.

## Restricciones
- No se reabastece por encima del nivel máximo salvo autorización explícita.
- Cada línea de orden no debe exceder 2000 unidades (límite operativo de bodega).

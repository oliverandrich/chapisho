// SPDX-License-Identifier: AGPL-3.0-or-later
// The tiles of a gallery show their new order while somebody drags one of them. The browser moves
// only a picture of the dragged image, and leaves the other tiles in place.
import { hasFile } from "../files.mjs";

const DURATION = 150;
const PALE = "opacity-40";

/** Let somebody drag the tiles of `rows`. `store` gets the old and the new place after a drop. */
export function makeSortable(rows, store) {
    let dragged = null;
    let before = [];
    // Where the pointer was when the tiles moved last.
    let last = null;

    const finish = () => {
        dragged?.classList.remove(PALE);
        dragged = null;
    };

    rows.addEventListener("dragstart", (event) => {
        const tile = event.target.closest?.("[data-tile]");
        if (!tile) return;

        event.stopPropagation();
        dragged = tile;
        before = [...rows.children];
        last = null;
    });

    rows.addEventListener("dragover", (event) => {
        if (!dragged || hasFile(event)) return;

        event.preventDefault();
        if (!dragged.isConnected) return;

        // Not in "dragstart", or the picture at the pointer would be pale too.
        dragged.classList.add(PALE);

        // After a move, the rows may break elsewhere, and another tile may lie below the pointer.
        // That one must not move back immediately.
        const { clientX: x, clientY: y } = event;
        const isResting = last && Math.hypot(x - last.x, y - last.y) < 4;
        if (isResting || rows.getAnimations({ subtree: true }).some(isMove)) return;

        const target = event.target.closest("[data-tile]");
        // A tile without a draggable image is still being uploaded.
        if (!target?.querySelector("img").draggable || target === dragged) return;

        const place = isPast(target, rows, x, y) ? target.nextSibling : target;
        if (place === dragged || place === dragged.nextSibling) return;

        last = { x, y };
        slide(rows, () => rows.insertBefore(dragged, place));
    });

    rows.addEventListener("drop", (event) => {
        if (!dragged || hasFile(event)) return;

        // The browser offers the dragged image as a file too, which the block would upload.
        event.preventDefault();
        event.stopPropagation();
        // An upload that began or ended meanwhile drew new tiles in the stored order.
        if (!dragged.isConnected) {
            finish();
            return;
        }

        const from = before.indexOf(dragged);
        const to = [...rows.children].indexOf(dragged);
        finish();
        if (from !== to) store(from, to);
    });

    // Without a drop, such as after Escape or outside of the gallery. A drop ended the move before.
    rows.addEventListener("dragend", () => {
        if (dragged?.isConnected) slide(rows, () => rows.replaceChildren(...before));
        finish();
    });
}

/** Whether the pointer is in the second half of a tile. One that fills its row has others above and
 * below, not beside it. */
function isPast(tile, rows, x, y) {
    const box = tile.getBoundingClientRect();
    const isAlone = box.width > rows.clientWidth * 0.9;
    return isAlone ? y > box.top + box.height / 2 : x > box.left + box.width / 2;
}

const isMove = (animation) => animation.id === "sorting";

/** Change the order, and let each tile slide from its old place to the new one. */
function slide(rows, change) {
    const tiles = [...rows.children];
    const places = tiles.map((tile) => tile.getBoundingClientRect());
    change();
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    tiles.forEach((tile, index) => {
        const { left, top } = tile.getBoundingClientRect();
        const from = `translate(${places[index].left - left}px, ${places[index].top - top}px)`;
        tile.animate(
            { transform: [from, "none"] },
            { id: "sorting", duration: DURATION, easing: "ease-out" },
        );
    });
}

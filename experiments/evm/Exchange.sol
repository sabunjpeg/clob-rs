pragma solidity 0.8.39;

// Component for trusted replay of admitted v1 commands on an ephemeral VM.
contract Exchange {
    struct Balance {
        uint64 baseFree;
        uint64 baseHeld;
        uint64 quoteFree;
        uint64 quoteHeld;
        bool exists;
    }

    struct Order {
        uint64 owner;
        uint64 price;
        uint64 remaining;
        uint64 sequence;
        bool buy;
    }

    // The heaps are indexed by (side, position). Id zero is a valid order.
    mapping(bool => uint64[]) private books;
    mapping(uint64 => uint256) private positions;
    mapping(uint64 => Order) public orders;
    mapping(uint64 => bool) public used;
    mapping(uint64 => Balance) public balances;
    uint64 public baseSupply;
    uint64 public quoteSupply;
    uint64 public nextSequence;

    error Rejected(uint8 reason);
    event Trade(uint64 maker, uint64 price, uint64 quantity);

    function fund(uint64 owner, uint64 base, uint64 quote) external {
        require(!balances[owner].exists);
        balances[owner] = Balance(base, 0, quote, 0, true);
        baseSupply += base;
        quoteSupply += quote;
    }

    function better(uint64 lhs, uint64 rhs) private view returns (bool) {
        Order storage a = orders[lhs];
        Order storage b = orders[rhs];
        if (a.price == b.price) return a.sequence < b.sequence;
        return a.buy ? a.price > b.price : a.price < b.price;
    }

    function setAt(uint64[] storage heap, uint256 i, uint64 id) private {
        heap[i] = id;
        positions[id] = i;
    }

    function bubbleUp(uint64[] storage heap, uint256 i, uint64 id) private {
        while (i != 0) {
            uint256 p = (i - 1) / 2;
            if (!better(id, heap[p])) break;
            setAt(heap, i, heap[p]);
            i = p;
        }
        setAt(heap, i, id);
    }

    function remove(uint64 id) private {
        uint64[] storage heap = books[orders[id].buy];
        uint256 i = positions[id];
        uint64 tail = heap[heap.length - 1];
        heap.pop();
        delete positions[id];
        delete orders[id];
        if (i == heap.length) return;
        if (i > 0 && better(tail, heap[(i - 1) / 2])) {
            bubbleUp(heap, i, tail);
            return;
        }
        while (2 * i + 1 < heap.length) {
            uint256 child = 2 * i + 1;
            if (child + 1 < heap.length && better(heap[child + 1], heap[child])) ++child;
            if (!better(heap[child], tail)) break;
            setAt(heap, i, heap[child]);
            i = child;
        }
        setAt(heap, i, tail);
    }

    function release(Balance storage bal, bool buy, uint64 price, uint64 quantity) private {
        if (buy) {
            uint64 amount = price * quantity;
            bal.quoteHeld -= amount;
            bal.quoteFree += amount;
        } else {
            bal.baseHeld -= quantity;
            bal.baseFree += quantity;
        }
    }

    function cancel(uint64 id, uint64 owner) external returns (uint64) {
        Order storage o = orders[id];
        if (o.remaining == 0) revert Rejected(7);
        if (o.owner != owner) revert Rejected(8);
        release(balances[owner], o.buy, o.price, o.remaining);
        remove(id);
        return id;
    }

    function matchOrder(uint64 owner, bool buy, uint64 limit, uint64 quantity)
        private returns (uint64 remaining)
    {
        remaining = quantity;
        uint64[] storage opposite = books[!buy];
        while (remaining != 0 && opposite.length != 0) {
            uint64 id = opposite[0];
            Order storage maker = orders[id];
            if (buy ? maker.price > limit : maker.price < limit) break;
            if (owner == maker.owner) revert Rejected(6);
            uint64 lots = remaining < maker.remaining ? remaining : maker.remaining;
            Balance storage buyer = balances[buy ? owner : maker.owner];
            Balance storage seller = balances[buy ? maker.owner : owner];
            uint64 hold = (buy ? limit : maker.price) * lots;
            uint64 proceeds = maker.price * lots;
            buyer.quoteHeld -= hold;
            buyer.quoteFree += hold - proceeds;
            buyer.baseFree += lots;
            seller.baseHeld -= lots;
            seller.quoteFree += proceeds;
            emit Trade(id, maker.price, lots);
            remaining -= lots;
            maker.remaining -= lots;
            if (maker.remaining == 0) remove(id);
        }
    }

    function place(uint64 id, uint64 owner, bool buy, uint64 price, uint64 quantity, bool gtc)
        external returns (uint64 orderId, uint64 rested, uint64 expired)
    {
        Balance storage bal = balances[owner];
        if (!bal.exists) revert Rejected(0);
        if (used[id]) revert Rejected(1);
        if (price == 0) revert Rejected(2);
        if (quantity == 0) revert Rejected(3);
        if (buy) {
            if (quantity > type(uint64).max / price) revert Rejected(4);
            uint64 hold = price * quantity;
            if (bal.quoteFree < hold) revert Rejected(5);
            bal.quoteFree -= hold;
            bal.quoteHeld += hold;
        } else {
            if (bal.baseFree < quantity) revert Rejected(5);
            bal.baseFree -= quantity;
            bal.baseHeld += quantity;
        }
        used[id] = true;
        uint64 remaining = matchOrder(owner, buy, price, quantity);
        if (remaining != 0 && gtc) {
            if (nextSequence == type(uint64).max) revert Rejected(4);
            orders[id] = Order(owner, price, remaining, nextSequence++, buy);
            uint64[] storage heap = books[buy];
            heap.push(id);
            bubbleUp(heap, heap.length - 1, id);
            return (id, remaining, 0);
        }
        if (remaining != 0) release(bal, buy, price, remaining);
        return (id, 0, remaining);
    }
}

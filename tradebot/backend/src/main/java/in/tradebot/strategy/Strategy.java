package in.tradebot.strategy;

import in.tradebot.historical.Candle;

public interface Strategy {
    enum Signal { HOLD, ENTER_LONG, EXIT }
    Signal onClosedBar(Candle candle, boolean inPosition);
}

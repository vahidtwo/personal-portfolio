package app.myinventory.assets

import androidx.annotation.DrawableRes
import app.myinventory.R

@DrawableRes
internal fun assetIcon(key: String): Int = when (key) {
    "gold", "gold_grams" -> R.drawable.pwa_asset_gold
    "silver", "silver_grams" -> R.drawable.pwa_asset_silver
    "car" -> R.drawable.pwa_asset_car
    "cash" -> R.drawable.pwa_asset_cash
    "coin_bahar" -> R.drawable.pwa_asset_coin_bahar
    "coin_emami" -> R.drawable.pwa_asset_coin_emami
    "coin_gram" -> R.drawable.pwa_asset_coin_gram
    "coin_half" -> R.drawable.pwa_asset_coin_half
    "coin_quarter" -> R.drawable.pwa_asset_coin_quarter
    "ada" -> R.drawable.pwa_asset_ada
    "btc" -> R.drawable.pwa_asset_btc
    "doge" -> R.drawable.pwa_asset_doge
    "eth" -> R.drawable.pwa_asset_eth
    "eur" -> R.drawable.pwa_asset_eur
    "matic" -> R.drawable.pwa_asset_matic
    "sol" -> R.drawable.pwa_asset_sol
    "usd" -> R.drawable.pwa_asset_usd
    "usdt" -> R.drawable.pwa_asset_usdt
    else -> R.drawable.pwa_asset_custom
}

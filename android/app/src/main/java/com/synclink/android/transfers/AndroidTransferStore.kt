package com.synclink.android.transfers

import android.content.Context

class AndroidTransferStore(context: Context) : TransferStore {
    private val prefs = context.applicationContext
        .getSharedPreferences("synclink_transfers", Context.MODE_PRIVATE)

    override fun load(): List<TransferRecord> =
        TransferRecordJson.decode(prefs.getString(KEY_TRANSFERS, null))

    override fun save(records: List<TransferRecord>) {
        prefs.edit()
            .putString(KEY_TRANSFERS, TransferRecordJson.encode(records))
            .apply()
    }

    private companion object {
        const val KEY_TRANSFERS = "transfers_v1"
    }
}

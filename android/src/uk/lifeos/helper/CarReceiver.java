package uk.lifeos.helper;

import android.bluetooth.BluetoothDevice;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Build;

import org.json.JSONException;
import org.json.JSONObject;

/** The phone joined or left a Bluetooth device. Only the chosen car counts. */
public class CarReceiver extends BroadcastReceiver {

    @Override
    public void onReceive(Context context, Intent intent) {
        String action = intent.getAction();
        if (action == null || !Prefs.linked(context)) return;
        BluetoothDevice device = Build.VERSION.SDK_INT >= 33
                ? intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE, BluetoothDevice.class)
                : intent.<BluetoothDevice>getParcelableExtra(BluetoothDevice.EXTRA_DEVICE);
        String car = Prefs.carAddress(context);
        if (device == null || car.isEmpty() || !car.equalsIgnoreCase(device.getAddress())) return;

        if (BluetoothDevice.ACTION_ACL_CONNECTED.equals(action)) {
            // Allowed from the background: a Bluetooth broadcast that needs BLUETOOTH_CONNECT (Android 12+)
            CarService.start(context, CarService.CONNECTED);
        } else if (BluetoothDevice.ACTION_ACL_DISCONNECTED.equals(action)) {
            if (CarService.running) {
                CarService.start(context, CarService.DISCONNECTED);
            } else {
                // Nothing running here: just tell Life OS (it stops a programme the car started, if any)
                final PendingResult pending = goAsync();
                final Context app = context.getApplicationContext();
                new Thread(() -> {
                    try {
                        JSONObject body = new JSONObject().put("event", "disconnected");
                        Api.post(app, "/api/radio/car", body);
                    } catch (JSONException ignored) {
                        // a fixed body: can't happen
                    } finally {
                        pending.finish();
                    }
                }).start();
            }
        }
    }
}

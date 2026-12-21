// macOS tool for working out the dial's Bluetooth protocol, for the Linux version.
// Attaches to the dial's existing connection (shared with the app or Ulanzi Studio), lists its GATT services
// and characteristics, and prints every notification as hex. Read-only: it never writes to the dial.
//
//   swiftc -O linux/tools/mac_gatt_sniff.swift -o /tmp/gatt-sniff && /tmp/gatt-sniff [seconds]
import CoreBluetooth
import Foundation

// Services the SDK knows about, and the standard ones; any connected peripheral with one of these is listed.
let candidates = ["1971", "192F", "1930", "1812", "180A", "180F"].map { CBUUID(string: $0) }
let start = Date()

final class Sniffer: NSObject, CBCentralManagerDelegate, CBPeripheralDelegate {
    var central: CBCentralManager!
    var peripherals: [CBPeripheral] = []

    override init() {
        super.init()
        central = CBCentralManager(delegate: self, queue: nil)
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        guard central.state == .poweredOn else { return print("bluetooth: state \(central.state.rawValue)") }
        let found = central.retrieveConnectedPeripherals(withServices: candidates)
        for p in found where p.name?.lowercased().contains("ulanzi") ?? true {
            print("peripheral: \(p.name ?? "?") \(p.identifier)")
            peripherals.append(p)
            p.delegate = self
            central.connect(p)  // attaches to the system's existing connection
        }
        if peripherals.isEmpty { print("no dial among connected peripherals: \(found.map { $0.name ?? "?" })") }
    }

    func centralManager(_ central: CBCentralManager, didConnect p: CBPeripheral) {
        p.discoverServices(nil)
    }

    func peripheral(_ p: CBPeripheral, didDiscoverServices error: Error?) {
        for s in p.services ?? [] { p.discoverCharacteristics(nil, for: s) }
    }

    func peripheral(_ p: CBPeripheral, didDiscoverCharacteristicsFor s: CBService, error: Error?) {
        print("service \(s.uuid)")
        for c in s.characteristics ?? [] {
            let props = c.properties
            let names = [(CBCharacteristicProperties.read, "read"), (.write, "write"),
                         (.writeWithoutResponse, "write-no-response"), (.notify, "notify"), (.indicate, "indicate")]
                .filter { props.contains($0.0) }.map { $0.1 }
            print("  characteristic \(c.uuid): \(names.joined(separator: " "))")
            if props.contains(.notify) || props.contains(.indicate) { p.setNotifyValue(true, for: c) }
            if props.contains(.read) { p.readValue(for: c) }
        }
    }

    func peripheral(_ p: CBPeripheral, didUpdateValueFor c: CBCharacteristic, error: Error?) {
        let hex = (c.value ?? Data()).map { String(format: "%02x", $0) }.joined(separator: " ")
        print(String(format: "%8.3f ", Date().timeIntervalSince(start)) + "\(c.uuid) (\(c.value?.count ?? 0)): \(hex)")
        fflush(stdout)
    }
}

setvbuf(stdout, nil, _IOLBF, 0)
let seconds = CommandLine.arguments.count > 1 ? Double(CommandLine.arguments[1]) ?? 30 : 30
let sniffer = Sniffer()
RunLoop.main.run(until: Date().addingTimeInterval(seconds))

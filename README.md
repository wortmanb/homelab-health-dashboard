# Homelab Health Dashboard

A comprehensive web dashboard for monitoring all critical services in Bret's homelab infrastructure. Combines monitoring of Kubernetes, Elasticsearch, Vault, Home Assistant, OpenClaw, and system resources in one clean interface.

## 🌟 Features

- **Real-time Service Monitoring:** Kubernetes cluster, Elasticsearch, HashiCorp Vault, Home Assistant, OpenClaw Gateway
- **System Resource Tracking:** Disk usage, memory consumption, load averages with intelligent thresholds  
- **Auto-refresh:** Configurable background updates (default: 30 seconds)
- **Manual Refresh:** Force immediate health checks with visual feedback
- **Responsive Design:** Works perfectly on desktop, tablet, and mobile
- **Status Indicators:** Color-coded health badges (healthy/warning/error)
- **Detailed Metrics:** Expandable details for each service (node counts, shard status, etc.)
- **Zero Dependencies:** Pure Python stdlib + modern web technologies

## 🎯 Services Monitored

| Service | What It Checks | Status Indicators |
|---------|---------------|------------------|
| **☸️ Kubernetes** | Node readiness, problem pods across all namespaces | Green: All nodes ready, no problem pods |
| **🔍 Elasticsearch** | Cluster health, shard status, node count | Green/Yellow/Red based on ES cluster status |
| **🔐 Vault** | Seal status, cluster connectivity | Green: Unsealed, Yellow: Sealed but reachable |
| **🏠 Home Assistant** | API connectivity, entity health | Green: <5% entities unavailable |
| **🤖 OpenClaw** | Process status, HTTP API health | Green: Process + API healthy |
| **💻 System Resources** | Disk usage, memory, load average | Warning: >80% disk, high load average |

## 🚀 Quick Start

```bash
# Clone the repository
git clone https://github.com/wortmanb/homelab-health-dashboard.git
cd homelab-health-dashboard

# Make executable
chmod +x dashboard.py

# Run the dashboard
./dashboard.py
```

**Access the dashboard:**
- Local: http://localhost:8767
- Network: http://friday.lab.thewortmans.org:8767

## 📋 Requirements

- **Python 3.8+** (uses stdlib only)
- **kubectl** configured for homelab cluster (`kubernetes-admin@homelab-kubespray` context)
- **vault** CLI with environment variables:
  - `VAULT_ADDR=https://vault.lab.thewortmans.org:8200`
  - `VAULT_SKIP_VERIFY=1`
- **Network access** to monitored services (ES, HA, OpenClaw)

## ⚙️ Configuration

Edit the `CONFIG` dictionary in `dashboard.py` to customize:

```python
CONFIG = {
    'port': 8767,                    # Web server port
    'refresh_interval': 30,          # Auto-refresh interval (seconds)
    'services': {                    # Add/remove/modify services
        'kubernetes': {...},
        'elasticsearch': {...},
        # ... add custom services
    }
}
```

### Adding Custom Services

The dashboard supports two types of service checks:

1. **Command-based checks:**
```python
'my_service': {
    'name': 'My Custom Service',
    'check_cmd': ['systemctl', 'is-active', 'my-service'],
    'timeout': 5
}
```

2. **HTTP-based checks:**
```python
'my_api': {
    'name': 'My API Service', 
    'url': 'http://localhost:8080/health',
    'headers': {'Authorization': 'Bearer token'},
    'timeout': 10
}
```

## 🖥️ Usage

### Dashboard Interface

- **Service Cards:** Each service shows status badge, message, and expandable details
- **🔄 Refresh Now:** Force immediate health check of all services
- **⏸️ Pause Auto-Refresh:** Stop/resume automatic background updates
- **Last Updated:** Timestamp of most recent health check

### API Endpoints

The dashboard exposes a simple REST API:

```bash
# Get raw health data (JSON)
curl http://localhost:8767/api/health

# Trigger manual refresh
curl http://localhost:8767/api/refresh
```

### Status Levels

- **🟢 Healthy:** Service operating normally
- **🟡 Warning:** Service functional but has issues (degraded performance, some failures)
- **🔴 Error:** Service down or critically impaired
- **⚫ Unknown:** Unable to determine status (timeout, parse error)

## 🔧 Installation as System Service

For persistent monitoring, install as a systemd service:

```bash
# Create service file
sudo tee /etc/systemd/system/homelab-health.service << EOF
[Unit]
Description=Homelab Health Dashboard
After=network.target

[Service] 
Type=simple
User=bret
WorkingDirectory=/home/bret/git/homelab-health-dashboard
ExecStart=/usr/bin/python3 dashboard.py
Restart=always
RestartSec=5
Environment=VAULT_ADDR=https://vault.lab.thewortmans.org:8200
Environment=VAULT_SKIP_VERIFY=1

[Install]
WantedBy=multi-user.target
EOF

# Enable and start
sudo systemctl enable homelab-health
sudo systemctl start homelab-health

# Check status
sudo systemctl status homelab-health
```

## 🎨 Design Philosophy

- **Single Source of Truth:** One dashboard for all homelab health monitoring
- **Performance First:** Lightweight, fast loading, minimal resource usage
- **Mobile Ready:** Responsive design for monitoring on any device
- **Extensible:** Easy to add new services and custom checks
- **Self-Contained:** No external dependencies, works offline (except for monitored services)

## 🧪 Testing

Test individual service checks:

```bash
# Test specific service function
python3 -c "
from dashboard import check_kubernetes
import json
print(json.dumps(check_kubernetes(), indent=2))
"

# Test HTTP endpoints
curl -s http://localhost:8767/api/health | jq '.health.kubernetes'
```

## 🛡️ Security Considerations

- **No Authentication:** Dashboard is read-only but exposes service status
- **Network Exposure:** Consider firewall rules if running on untrusted networks
- **Credentials:** HA token hardcoded (acceptable for internal homelab use)
- **Vault Access:** Uses existing Vault CLI authentication

## 🚧 Future Enhancements

- [ ] **Historical Tracking:** Service uptime graphs and incident history
- [ ] **Alerting:** Email/Telegram notifications for service failures
- [ ] **Custom Dashboards:** User-configurable service grouping and layouts
- [ ] **Performance Metrics:** Response time tracking and trending
- [ ] **Dark/Light Mode:** Theme switching
- [ ] **Export Data:** CSV/JSON export of health history

## 📊 Dashboard Screenshot

The dashboard provides a clean, modern interface showing all services at a glance:

- Color-coded status badges for instant health assessment
- Detailed metrics for each service (expandable cards)
- Responsive grid layout that adapts to any screen size
- Real-time updates with manual refresh capability
- Professional dark theme optimized for long-term monitoring

## 🤝 Contributing

This dashboard is designed for Bret's specific homelab setup but can be adapted for other environments:

1. **Fork the repository** 
2. **Modify the CONFIG section** for your services
3. **Add custom service check functions** as needed
4. **Update the README** with your specific setup details

## 📄 License

MIT License - Feel free to adapt for your own homelab monitoring needs.

---

**Built for nightly build #19** — Part of the Friday AI homelab automation stack 🤖
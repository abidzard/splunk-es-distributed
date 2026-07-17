# 🛡️ Splunk Enterprise Security Distributed Architecture

[![Splunk](https://img.shields.io/badge/splunk-%23000000.svg?style=for-the-badge&logo=splunk&logoColor=white)](#)
[![Enterprise Security](https://img.shields.io/badge/Enterprise_Security-F7EE9E.svg?style=for-the-badge&logo=security&logoColor=black)](#)
[![Linux](https://img.shields.io/badge/Linux-FCC624?style=for-the-badge&logo=linux&logoColor=black)](#)

A high-availability, production-grade distributed deployment of **Splunk Enterprise** and **Splunk Enterprise Security (ES)**. This repository documents a massive, highly-scalable architecture integrating SOAR, UBA, and comprehensive management tiers, representing a true enterprise-grade SIEM backbone.

---

## 🏗️ Architecture Topology (SANGFOR VM Environment)

```mermaid
flowchart TD
    %% Users & Load Balancer
    Users(Users) --> LB{Load Balancer}

    %% Search Tier
    subgraph SearchTier ["Search Tier"]
        SH1("Search Head 1<br>(ES)")
        SH2("Search Head 2")
        SH3("Search Head 3")
        SHDep("Search Head<br>Deployer")
    end
    
    LB --> SH1 & SH2 & SH3

    %% Indexing Tier
    subgraph IndexingTier ["Indexing Tier"]
        BME("Bare Metal Envy")
        IDX1("Indexer 1")
        IDX2("Indexer 2")
        IDX3("Indexer 3")
        CM("Cluster Master")
    end
    
    SH1 & SH2 & SH3 --> IDX1 & IDX2 & IDX3
    SHDep -.-> SH1 & SH2 & SH3
    CM -.-> IDX1 & IDX2 & IDX3

    %% Premium Apps
    subgraph PremiumApps ["Security Intelligence"]
        SOAR("Splunk SOAR")
        UBA("Splunk UBA")
    end
    
    SH1 & SH2 & SH3 -.-> SOAR
    SH1 & SH2 & SH3 -.-> UBA

    %% Forwarding Tier
    subgraph ForwardingTier ["Forwarding Tier"]
        HF1("Heavy Forwarder 1")
        HF2("Heavy Forwarder 2")
        HF3("Heavy Forwarder 3")
    end
    
    HF1 & HF2 & HF3 -- port 9997 --> IDX1 & IDX2 & IDX3

    %% Data Sources
    subgraph DataSources ["Data Sources"]
        Syslog("Syslog Linux<br>192.168.194.183")
        FWDLinux("Forwarders Linux")
        App("Application")
        Firewall("Firewall")
        Other("Other Data Source")
        
        FreeBSD("FreeBSD Server<br>Log Audit") -.->|via syslog| Syslog
    end
    
    Syslog & FWDLinux & App & Firewall & Other -.-> HF1 & HF2 & HF3
    Syslog -- port 9997 --> FWDLinux

    %% Management Tier
    subgraph ManagementTier ["Management Tier"]
        SM("Splunk Management<br>- License Master<br>- Monitoring Console")
        AM("Splunk Agent<br>Management")
    end
    
    SM -.->|port 8089| SearchTier
    SM -.->|port 8089| IndexingTier
    SM -.->|port 8089| ForwardingTier

    %% Styling
    classDef splunk fill:#000000,stroke:#fff,stroke-width:2px,color:#fff;
    classDef mgmt fill:#F7EE9E,stroke:#333,stroke-width:2px,color:#333;
    classDef premium fill:#FF5A00,stroke:#fff,stroke-width:2px,color:#fff;
    
    class IDX1,IDX2,IDX3,SH1,SH2,SH3,BME splunk;
    class CM,SHDep,SM,AM mgmt;
    class SOAR,UBA premium;
```

## 📊 Cluster & Tier Specifications

This architecture is hosted on a **SANGFOR VM** environment and scales across multiple functional tiers:

1. **Search Tier:** 3 Clustered Search Heads (running Splunk Enterprise Security) behind a Load Balancer, managed by a dedicated Search Head Deployer.
2. **Indexing Tier:** 3 Indexers in a cluster, managed by a Cluster Master, providing high availability (RF/SF) for ingested data. Includes a dedicated bare-metal indexer (`Bare Metal Envy`).
3. **Forwarding Tier:** 3 Heavy Forwarders (HFs) handling data parsing, masking, and routing (via Auto Load Balancing) to the Indexer Tier.
4. **Security Intelligence:** Integrated tightly with **Splunk SOAR** (Security Orchestration, Automation, and Response) and **Splunk UBA** (User Behavior Analytics).
5. **Management Tier:** Centralized management via License Master, Monitoring Console, and Agent Management.

---

## 📁 Configuration Structure

To demonstrate Configuration-as-Code (CaC) and modular management, the `configs/` directory is organized precisely into deployment bundles for each node type:

- 📂 `agent-management/` - Configurations for endpoint agents.
- 📂 `cluster-manager/` - Configurations for managing the Indexer Cluster (e.g., `server.conf` for indexing policies).
- 📂 `deployment-apps/` - Apps pushed via the Deployment Server to Universal Forwarders.
- 📂 `heavy-forwarder/` - Routing, inputs, and parsing rules (`outputs.conf`, `props.conf`).
- 📂 `idx/` - Indexer-specific base configurations.
- 📂 `parsing-configuration/` - Granular regex, sourcetype definitions, and transforms for raw data like FreeBSD and Firewall logs.
- 📂 `search-head-cluster/` - Configurations distributed across SH1, SH2, and SH3.
- 📂 `search-head-deployer/` - Apps and settings pushed to the Search Head Cluster (including ES apps).

---

## 🛡️ SIEM Use Cases & Detections (Splunk ES)

With data flowing from diverse sources (FreeBSD Syslog, Firewalls, Applications), the following use cases were implemented:

1. **Brute Force Detection:** Correlated multiple failed login attempts across Linux servers and Active Directory.
2. **Malware Beaconing:** Detected periodic, repetitive outbound network connections to unknown IP addresses using Firewall traffic logs.
3. **Lateral Movement Tracking:** Monitored administrative credential usage across multiple endpoints using UBA integration.

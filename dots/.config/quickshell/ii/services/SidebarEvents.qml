pragma Singleton
import Quickshell

// The bar can listen for background replies without starting either service.
Singleton {
    signal responseFinished()
}

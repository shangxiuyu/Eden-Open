import { useState, useCallback, useEffect } from "react";
import type { RefObject } from "react";
import { useWalletStore } from "@/store/walletStore";
import {
  MiniProgramCashierDialog,
  MiniProgramOrderDetails,
} from "../features/MiniProgramCashierDialog";

interface UseMiniProgramOpenGatewayOptions {
  iframeRef: RefObject<HTMLIFrameElement | null>;
  appId: string;
  appName?: string;
  appIcon?: string;
}

interface PendingPaymentRequest {
  requestId: string;
  order: MiniProgramOrderDetails;
}

export function useMiniProgramOpenGateway({
  iframeRef,
  appId,
  appName,
  appIcon,
}: UseMiniProgramOpenGatewayOptions) {
  const [pendingPayment, setPendingPayment] = useState<PendingPaymentRequest | null>(null);
  const { balance: payerBalance, fetchWallet, setBalance } = useWalletStore();
  const [busy, setBusy] = useState(false);
  const [payError, setPayError] = useState("");

  const refreshBalance = useCallback(async () => {
    fetchWallet(true);
  }, [fetchWallet]);

  useEffect(() => {
    fetchWallet();
  }, [fetchWallet]);

  const postToIframe = useCallback(
    (method: string, params: Record<string, any>) => {
      iframeRef.current?.contentWindow?.postMessage(
        {
          jsonrpc: "2.0",
          method,
          params,
        },
        "*"
      );
    },
    [iframeRef]
  );

  const handleLoginRequest = useCallback(
    async (requestId: string) => {
      try {
        const res = await fetch("/api/open/auth/userinfo", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ appId }),
        });
        const data = await res.json();
        if (!res.ok || !data.success) {
          postToIframe("eden.login_result", {
            requestId,
            success: false,
            error: data.error || "获取账号信息失败",
          });
          return;
        }

        const codeRes = await fetch("/api/open/auth/code", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ appId }),
        });
        const codeData = await codeRes.json();
        if (!codeRes.ok || !codeData.success || !codeData.code) {
          postToIframe("eden.login_result", {
            requestId,
            success: false,
            error: codeData.error || "创建登录凭证失败",
            code: "AUTH_CODE_FAILED",
          });
          return;
        }

        postToIframe("eden.login_result", {
          requestId,
          success: true,
          openId: data.openId,
          nickname: data.nickname,
          avatar: data.avatar,
          code: codeData.code,
        });
      } catch (err: any) {
        postToIframe("eden.login_result", {
          requestId,
          success: false,
          error: err.message || "账号网关通信异常",
        });
      }
    },
    [appId, postToIframe]
  );

  const handlePrepayRequest = useCallback(
    async (requestId: string, params: any) => {
      setPayError("");
      try {
        const res = await fetch("/api/open/pay/prepay", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            appId,
            amount: params.amount,
            title: params.title,
            description: params.description,
            outTradeNo: params.outTradeNo,
            extra: params.extra,
          }),
        });
        const data = await res.json();
        if (res.ok && data.success && data.order) {
          if (typeof data.payerBalance === "number") {
            setBalance(data.payerBalance);
          }
          setPendingPayment({
            requestId,
            order: {
              orderId: data.order.orderId,
              appId: data.order.appId,
              title: data.order.title,
              description: data.order.description,
              amount: data.order.amount,
              outTradeNo: data.order.outTradeNo,
              extra: data.order.extra,
            },
          });
        } else {
          postToIframe("eden.payment_result", {
            requestId,
            success: false,
            error: data.error || "预创建订单失败",
            code: "PREPAY_FAILED",
          });
        }
      } catch (err: any) {
        postToIframe("eden.payment_result", {
          requestId,
          success: false,
          error: err.message || "支付网关通信异常",
          code: "NETWORK_ERROR",
        });
      }
    },
    [appId, postToIframe]
  );

  const handleMiniProgramMessage = useCallback(
    (data: any) => {
      if (!data || typeof data !== "object") return false;

      if (data.method === "eden.login") {
        const reqId = data.params?.requestId || `${Date.now()}`;
        handleLoginRequest(reqId);
        return true;
      }

      if (data.method === "eden.requestPayment") {
        const reqId = data.params?.requestId || `${Date.now()}`;
        handlePrepayRequest(reqId, data.params || {});
        return true;
      }

      return false;
    },
    [handleLoginRequest, handlePrepayRequest]
  );

  const confirmPayment = useCallback(async () => {
    if (!pendingPayment) return;
    setBusy(true);
    setPayError("");

    try {
      const res = await fetch("/api/open/pay/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ orderId: pendingPayment.order.orderId }),
      });
      const data = await res.json();

      if (res.ok && data.success) {
        if (typeof data.payerBalance === "number") {
          setBalance(data.payerBalance);
        }
        postToIframe("eden.payment_result", {
          requestId: pendingPayment.requestId,
          success: true,
          orderId: pendingPayment.order.orderId,
          txnId: data.txnId || data.order?.txnId,
          receipt: data.receipt,
          outTradeNo: pendingPayment.order.outTradeNo,
          amount: pendingPayment.order.amount,
          extra: pendingPayment.order.extra,
        });
        setPendingPayment(null);
      } else {
        const errMsg = data.error || "扣款清算失败";
        setPayError(errMsg);
        if (data.code === "INSUFFICIENT_BALANCE") {
          if (typeof data.balance === "number") setBalance(data.balance);
        }
      }
    } catch (err: any) {
      setPayError(err.message || "网络请求异常");
    } finally {
      setBusy(false);
    }
  }, [pendingPayment, postToIframe]);

  const cancelPayment = useCallback(async () => {
    if (!pendingPayment) return;
    const req = pendingPayment;
    setPendingPayment(null);
    setPayError("");
    setBusy(false);

    try {
      await fetch("/api/open/pay/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ orderId: req.order.orderId }),
      });
    } catch (_) {}

    postToIframe("eden.payment_result", {
      requestId: req.requestId,
      success: false,
      cancelled: true,
      code: "USER_CANCEL",
      error: "用户已取消支付",
      outTradeNo: req.order.outTradeNo,
      amount: req.order.amount,
    });
  }, [pendingPayment, postToIframe]);

  const cashierModal = pendingPayment ? (
    <MiniProgramCashierDialog
      open={true}
      order={pendingPayment.order}
      appName={appName}
      appIcon={appIcon}
      payerBalance={payerBalance}
      busy={busy}
      error={payError}
      onConfirm={confirmPayment}
      onCancel={cancelPayment}
      onBalanceUpdated={(newBal) => setBalance(newBal)}
    />
  ) : null;

  return {
    handleMiniProgramMessage,
    cashierModal,
    refreshBalance,
  };
}

// 2026.6.24
//*********************************************************************
//** CH9433 USB转CAN接口库											 ** 
//** Copyright(C)WCH 2026                                            **
//** http://wch.cn                                                   ** 
//*********************************************************************
//** USBCAN   V1.1                                                   ** 
//** USB转CAN接口库					                                 **
//** 开发环境：C/C++, VS2019                                         **
//** 支持芯片: CH9433												 ** 
//** 运行环境：Windows  xp/7/8/8.1/10/11							 **
//*********************************************************************

#ifndef _USBCAN_H
#define _USBCAN_H

//USBCAN的ID，用于确认设备
#define CanIDString "VID_1A86&PID_5610"

//状态码,对应CanRecvData结构内的nStateFlag参数
#define Can_TX_mailbox_0_finish		0x01	//可上报发送完成事件
#define Can_TX_mailbox_1_finish		0x02	//可上报发送完成事件
#define Can_TX_mailbox_2_finish		0x04	//可上报发送完成事件
#define Can_RX_mailbox_0_full		0x08	//可记录 RX full 事件，继续读取
#define Can_RX_mailbox_0_overflow	0x10	//上报 RX overflow，记录丢帧风险	
#define Can_RX_mailbox_1_full		0x20	//可记录 RX full 事件，继续读取
#define Can_RX_mailbox_1_overflow	0x40	//上报 RX overflow，记录丢帧风险	
#define Can_error_summary			0x80	//出错，需调用CanRecovery执行错误寄存器检查和恢复流程
#define Can_Read_Data_Failed		0xF1	//CanRecvCallback会返回此值，表示读取数据出错，可能需要关闭设备后重新打开

//CanRecovery解析错误后返回的错误码
#define CAN_ERROR_NO_ERROR			0x00	//无错误，或已从错误恢复
#define CAN_ERROR_BUS_OFF			0x01	//BUS-OFF
#define CAN_ERROR_TX_PASSIVE		0x02	//TX PASSIVE
#define CAN_ERROR_RX_PASSIVE		0x03	//RX PASSIVE
#define CAN_ERROR_TX_WARNING		0x04	//TX WARNING
#define CAN_ERROR_RX_WARNING		0x05	//RX WARNING

typedef struct _CanCfg {	
	ULONG nWorkMode;						//工作模式， 正常：0 环回：1  静默：2  静默环回：3
	BOOL  bOneShot;							//启用one-shot模式，关闭:FALSE(默认)，开启：TRUE
	ULONG nBaudRate;						//波特率
}CanCfg, * PCanCfg;

//接收帧数据和CAN状态使用
typedef struct _CanRecvData {
	ULONG nNum;								//Data数组的有效个数,最大值不超过4
	struct {
		UCHAR nType;						//包类型，0：帧数据，1：状态
		union {
			UCHAR nStateFlag;				//nType为1时有效，指示状态码
			struct {
				UCHAR nSize;				//帧数据缓冲区Buf内帧数据的有效长度
				ULONG32 FrameId;			//帧ID
				UCHAR Buf[8];				//帧数据缓冲区
				BOOL bExtend;				//是否扩展帧，TRUE为扩展帧
				BOOL bRemote;				//是否远程帧，TRUE为远程帧
			} Frame;						//nType为0时有效，包含帧数据
		};
	}Data[4];
}CanRecvData, * PCanRecvData;


#ifdef __cplusplus
extern "C" {
#endif

	typedef	VOID(CALLBACK* CanDevNotification) (	// 插拔通知回调
		ULONG				nAction);				// 插入或拔出状态，拔出：0；插入：3

	typedef VOID(CALLBACK* CanRecvCallback)(		// 数据接收回调
		ULONG				nIndex,					// 接收的数据对应的设备序号或句柄（取决于设置回调时传入的值），用于区分接收数据的设备
		PCanRecvData		pBuf);					// 接收的数据或状态缓冲区

	VOID WINAPI DLLInit();							// 初始化USBCAN库，不可重复调用

	CONST CHAR* WINAPI CanGetDevName(				// 枚举设备，成功返回指向设备名的缓冲区，失败返回NUL
		ULONG				nIndex);				// 设备序号，取值[0, 15

	HANDLE WINAPI CanOpenDev(						// 打开设备，成功返回设备句柄; 失败返回INVALID_HANDLE_VALUE
		ULONG				nIndex,					// CanGetDevName枚举设备时的设备序号
		ULONG				nTimeOut,				// 发送数据的超时时间，单位ms，为0xFFFFFFFF则持续阻塞(默认)
		PCanCfg				pParam);				// CAN的配置参数，指向CanCfg结构定义的结构体

	VOID  WINAPI CanCloseDev(						// 关闭设备
		ULONG				nIndex);				// CanOpenDev打开设备时传入的序号，或其返回的设备句柄

	BOOL WINAPI CanRegisterDevNotification(			// 注册插拔通知，成功返回TRUE；失败返回FALSE
		ULONG				nIndex,					// CanGetDevName枚举设备时的设备序号
		PCHAR				szDeviceID,				// 可选参数,指向字符串,指定被监控的设备的ID,字符串以\0终止
		CanDevNotification	Func);					// 插拔回调，传入NULL则取消

	INT WINAPI CanSendFrame(						// 发送帧，失败返回-1，超时返回0，成功返回1
		ULONG				nIndex,					// CanOpenDev打开设备时传入的序号，或其返回的设备句柄
		UCHAR*				pBuf,					// 帧缓冲区
		UCHAR				nSize,					// 设置要发送的帧的长度，取值[0,8]
		ULONG				FrameID,				// 帧ID
		BOOL				bExtend,				// 是否扩展帧，TRUE表示为扩展帧
		BOOL				bRemote);				// 是否远程帧，TRUE表示为远程帧

	INT WINAPI CanRecvFrame(						// 以查询方式接收帧数据,失败返回-1，未读到数据返回0，成功返回1
		ULONG				nIndex,					// CanOpenDev打开设备时传入的序号，或其返回的设备句柄
		PCanRecvData		pBuf);					// 用于接收数据的缓冲区

	BOOL WINAPI CanSetRecvCallback(					// 设置数据和状态接收回调,调用方法后，将使用回调方法接收数据，此方法与CanRecvFrame互斥
		ULONG				nIndex,					// CanOpenDev打开设备时传入的序号，或其返回的设备句柄
		CanRecvCallback		Func);					// 回调函数，传入NULL则取消hDev的接收

	BOOL WINAPI CanRecovery(						// 用于恢复设备的状态，接收到状态Can_error_summary时，调用此方法。成功返回TRUE；失败返回FALSE
		ULONG				nIndex,					// CanOpenDev打开设备时传入的序号，或其返回的设备句柄
		UCHAR				nStateFlag,				// 接收到状态数据时，CanRecvData的nStateFlag参数值
		BOOL				bReStart,				// CAN进入bus-off的情况下，是否restart
		PULONG				pErrCode);				// 返回解析nStateFlag后的错误码

	BOOL WINAPI CanReset(							// 复位，成功返回TRUE；失败返回FALSE
		ULONG				nIndex);				// CanOpenDev打开设备时传入的序号，或其返回的设备句柄


#ifdef __cplusplus
}
#endif

#endif // !_USBCAN_H
